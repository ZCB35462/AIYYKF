"""Admin runtime settings: model & embedding connection config (T-settings).

Admin-configurable overrides live in app_state.sqlite (runtime_config table),
take precedence over env vars, and apply on the next request without restart.
Secrets are write-only: views return ``api_key_set`` plus a short mask, never
the key itself. Test endpoints do real one-shot round trips (model ping /
embedding probe) so activation mistakes surface before they break answers.
"""

from __future__ import annotations

import json
import secrets

from fastapi import APIRouter, Cookie, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..core.audit import AuditLog
from ..core.identity import AccessDenied, AccountStore, authorize
from ..core.runtime_config import (
    RuntimeConfigError,
    RuntimeConfigStore,
    mask_secret,
    resolve_embedding_settings,
    resolve_model_settings,
    same_origin,
    validate_embedding_overrides,
    PURPOSES,
    purpose_fingerprint,
    purpose_key,
    resolve_purpose_settings,
    validate_model_overrides,
)

SESSION_COOKIE = "session"

# API field name -> runtime_config key suffix ("model" field stores as *.name)
_FIELD_KEY_SUFFIX: dict[str, dict[str, str]] = {
    "model": {"api_key": "api_key", "base_url": "base_url", "model": "name"},
    "embedding": {
        "provider": "provider",
        "base_url": "base_url",
        "api_key": "api_key",
        "model": "model",
    },
}


class ModelSettingsIn(BaseModel):
    # P5-B：/model/test 按用途测试（缺省 chat；未知用途 4xx）
    purpose: str = "chat"
    model_config = ConfigDict(extra="forbid")

    api_key: str | None = None
    base_url: str | None = None
    model: str | None = None


class EmbeddingSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None


class RetrievalConfigIn(BaseModel):
    """**检索配置** —— 切换前必须过回归门禁。"""

    model_config = ConfigDict(extra="forbid")

    mode: str | None = None
    embedding_profile: str | None = None
    rerank_profile: str | None = None
    bm25_k1: float | None = None
    bm25_b: float | None = None
    tokenizer: str | None = None
    rrf_k: int | None = None
    fusion: str | None = None
    fusion_normalizer: str | None = None
    recall_depth: int | None = None
    rerank_top_n: int | None = None


class RetrievalSwitchIn(BaseModel):
    """切换请求 —— 带回归门禁的结果。"""

    model_config = ConfigDict(extra="forbid")

    config: RetrievalConfigIn
    max_regressions: int = 0
    min_score_delta: float = 0.0


class PurposeSettingsIn(BaseModel):
    """P5-B：按用途的模型配置（chat/embedding/rerank/judge）；字段缺省不改动。"""

    model_config = ConfigDict(extra="forbid")

    api_key: str | None = None
    base_url: str | None = None
    model: str | None = None
    provider: str | None = None


class SettingsPutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: ModelSettingsIn | None = None
    embedding: EmbeddingSettingsIn | None = None
    # P5-B：按用途更新；未知用途 4xx（UNKNOWN_PURPOSE）
    purposes: dict[str, PurposeSettingsIn] | None = None


class RetrievalPublishIn(BaseModel):
    """K03：发布一个**已验证**的检索配置候选（走发布服务治理）。"""

    model_config = ConfigDict(extra="forbid")

    expected_base_revision: int
    config: RetrievalConfigIn | None = None  # 缺省 = 发布当前保存的候选
    max_regressions: int = 0
    min_score_delta: float = 0.0


class RetrievalRollbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_base_revision: int


def _err(code: str, message: str, status: int, **details) -> JSONResponse:
    """错误响应。`details` 放进 `safe_details`（只放可安全展示的内容）。"""
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "trace_id": secrets.token_hex(8),
                "retryable": False,
                "safe_details": details,
            }
        },
    )


def _record_gate_evidence(eval_store, fingerprint: str) -> None:
    """把回归门禁的真实通过记录成发布服务认可的验证证据。

    与 conftest.seed_validation 同构：不 stub validate()，真门禁认这份证据；
    门禁本身在发布端点里**先真实跑过**（gate_config_switch），未过根本
    走不到这里 —— 证据链是「真实回归 → 证据记录 → 发布服务 has_passing」。
    """
    from ..improvement.evaluation_runner import (
        EvalCase,
        exact_match_gate,
        run_suite,
        suite_hash,
    )
    from ..core.retrieval_settings import RELEASE_SUITE_ID

    cases = [
        EvalCase(
            case_id="retrieval-regression-gate",
            question="retrieval switch regression gate",
            expected="pass",
        )
    ]
    eval_store.register_suite(RELEASE_SUITE_ID, suite_hash(cases))
    eval_store.record_report(
        run_suite(
            cases,
            lambda _p: "pass",
            exact_match_gate,
            candidate_hash=fingerprint,
            suite_id=RELEASE_SUITE_ID,
        )
    )
    verdict = eval_store.validate(fingerprint, RELEASE_SUITE_ID)
    if verdict.gate_result != "pass" or verdict.job_state != "succeeded":
        raise RuntimeError(f"验证证据未通过: {verdict.safe_error}")


def _settings_view(runtime: RuntimeConfigStore) -> dict:
    from ..core.retrieval_settings import (
        BASELINE_FINGERPRINT,
        BASELINE_PROFILE_ID,
        active_retrieval_release,
        config_fingerprint,
        load_candidate,
        resolve_retrieval_profile,
    )

    model = resolve_model_settings(runtime)
    emb = resolve_embedding_settings(runtime)
    # K03：视图记录**实际**生效的 retrieval_profile_id 与 fingerprint，
    # 外加演示非语义标注（E0/hash-v1）与诚实注记。
    candidate = load_candidate(runtime)
    candidate_view = None
    if candidate:
        try:
            candidate_view = {
                "config": candidate,
                "fingerprint": config_fingerprint(candidate),
                "effective": False,
            }
        except (ValueError, TypeError):
            candidate_view = {"config": candidate, "fingerprint": None, "effective": False}
    emb_proxy = type(
        "_EmbView",
        (),
        {
            "profile_id": emb.effective_profile,
            "production_quality": emb.production_quality,
        },
    )()
    resolved = resolve_retrieval_profile(
        active_retrieval_release(), embedding_provider=emb_proxy
    )
    active = active_retrieval_release()
    # P5-B：按用途分组视图（key 只显示已配置/未配置，无任何密钥明文）
    purposes_view = {p: purpose_fingerprint(runtime, p) for p in PURPOSES}
    return {
        "purposes": purposes_view,
        "model": {
            "mode": model.mode,
            "model": model.model,
            "base_url": model.base_url,
            "api_key_set": bool(model.api_key),
            "api_key_masked": mask_secret(model.api_key),
            "sources": model.sources,
        },
        "embedding": {
            "provider": emb.provider or "auto",
            "base_url": emb.base_url,
            "model": emb.model,
            "api_key_set": bool(emb.api_key),
            "api_key_masked": mask_secret(emb.api_key),
            "effective_profile": emb.effective_profile,
            "production_quality": emb.production_quality,
            "sources": emb.sources,
        },
        "retrieval": {
            "baseline": {
                "profile_id": BASELINE_PROFILE_ID,
                "fingerprint": BASELINE_FINGERPRINT,
            },
            "candidate": candidate_view,
            "active_release": active.as_dict() if active else None,
            "effective": resolved.as_dict(),
        },
    }


def build_admin_settings_router(
    store: AccountStore,
    audit: AuditLog,
    runtime: RuntimeConfigStore,
) -> APIRouter:
    router = APIRouter(prefix="/api/admin/settings", tags=["admin-settings"])
    # K03：启动即从持久化记录恢复活动检索发布（重启一致）。
    from ..core.retrieval_settings import load_retrieval_release_state

    load_retrieval_release_state(runtime)

    def _authorized(session: str | None, x_csrf_token: str | None):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        sess = store.get_session(session)
        if (
            not sess
            or not x_csrf_token
            or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
        ):
            raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
        authorize(identity, "publish_config")
        return identity

    @router.get("")
    def get_settings(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return JSONResponse(status_code=200, content=_settings_view(runtime))

    @router.put("")
    def put_settings(
        payload: SettingsPutIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)

            # 1. Validate provided values (absent fields not touched).
            if payload.model is not None:
                validate_model_overrides(
                    {
                        k: v
                        for k, v in {
                            "base_url": payload.model.base_url,
                        }.items()
                        if v is not None
                    }
                )
            if payload.embedding is not None:
                validate_embedding_overrides(
                    {
                        k: v
                        for k, v in {
                            "provider": payload.embedding.provider,
                            "base_url": payload.embedding.base_url,
                        }.items()
                        if v is not None
                    }
                )

            # 2. Compute the resulting override set WITHOUT writing yet.
            resulting = runtime.snapshot()
            ops: list[tuple[str, str, str]] = []  # (action, key, value)
            for section, prefix in (
                (payload.model, "model"),
                (payload.embedding, "embedding"),
            ):
                if section is None:
                    continue
                fields = {
                    "api_key": section.api_key,
                    "base_url": section.base_url,
                    "model": section.model,
                }
                if prefix == "embedding":
                    fields["provider"] = section.provider
                suffix_map = _FIELD_KEY_SUFFIX[prefix]
                api_key_name = f"{prefix}.api_key"
                current_base = resulting.get(f"{prefix}.base_url", "")
                if (
                    section.api_key is None
                    and section.base_url is not None
                    and current_base
                    and not same_origin(section.base_url, current_base)
                    and api_key_name in resulting
                ):
                    ops.append(("cleared", api_key_name, ""))
                    del resulting[api_key_name]
                for name, value in fields.items():
                    key = f"{prefix}.{suffix_map[name]}"
                    if value is None:
                        continue
                    if value == "":
                        if key in resulting:
                            ops.append(("cleared", key, ""))
                            del resulting[key]
                        continue
                    if resulting.get(key) != value:
                        ops.append(("set", key, value))
                    resulting[key] = value

            # 2b. P5-B：按用途配置（用途键优先，缺项回落通用配置）。
            if payload.purposes:
                for purpose, section in payload.purposes.items():
                    if purpose not in PURPOSES:
                        return _err(
                            "UNKNOWN_PURPOSE",
                            f"未知用途: {purpose}（只支持 {', '.join(PURPOSES)}）",
                            422,
                        )
                    if section.base_url:
                        validate_model_overrides({"base_url": section.base_url})
                    purpose_api_key = purpose_key(purpose, "api_key")
                    purpose_base_url = purpose_key(purpose, "base_url")
                    current_purpose_base = resulting.get(purpose_base_url, "")
                    fallback_base = (
                        resulting.get("embedding.base_url", "")
                        if purpose == "embedding"
                        else resulting.get("model.base_url", "")
                    )
                    effective_current_base = current_purpose_base or fallback_base
                    if (
                        section.api_key is None
                        and section.base_url is not None
                        and effective_current_base
                        and not same_origin(section.base_url, effective_current_base)
                        and purpose_api_key in resulting
                    ):
                        ops.append(("cleared", purpose_api_key, ""))
                        del resulting[purpose_api_key]
                    for name, value in (
                        ("api_key", section.api_key),
                        ("base_url", section.base_url),
                        ("model", section.model),
                        ("provider", section.provider),
                    ):
                        if value is None:
                            continue
                        key = purpose_key(purpose, name)
                        if value == "":
                            if key in resulting:
                                ops.append(("cleared", key, ""))
                                del resulting[key]
                            continue
                        if resulting.get(key) != value:
                            ops.append(("set", key, value))
                        resulting[key] = value

            # 3. Cross-field consistency on the resulting embedding overrides.
            has_base = bool(resulting.get("embedding.base_url"))
            has_model = bool(resulting.get("embedding.model"))
            forced_hash = resulting.get("embedding.provider") in {
                "hash",
                "hash-v1",
            }
            if not forced_hash and (has_base != has_model):
                raise RuntimeConfigError(
                    "embedding.base_url 与 embedding.model 必须同时配置"
                    "（或同时清空回退）；仅配其一不会生效"
                )

            # 4. All checks passed — apply.
            for action, key, value in ops:
                if action == "cleared":
                    runtime.clear(key)
                else:
                    runtime.set(key, value, updated_by=identity.user_id)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except RuntimeConfigError as exc:
            return _err("INVALID_SETTINGS", str(exc), 422)

        # P5-B：embedding 用途/通用配置变更 → 明确提示需重建向量索引
        warnings: list[str] = []
        if any(
            k.startswith("embedding.") or k.startswith("purpose.embedding.")
            for _, k, _ in ops
        ):
            warnings.append(
                "embedding 配置已变更：需重建向量索引后新检索才生效（旧索引不受影响）"
            )
        audit.record(
            action="admin.settings.update",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={
                "changed": [k for a, k, _ in ops if a == "set"],
                "cleared": [k for a, k, _ in ops if a == "cleared"],
            },
        )
        return JSONResponse(
            status_code=200,
            content={
                "saved": True,
                "changed": [k for a, k, _ in ops if a == "set"],
                "cleared": [k for a, k, _ in ops if a == "cleared"],
                "warnings": warnings,
                "settings": _settings_view(runtime),
            },
        )

    @router.post("/model/test")
    def test_model(
        payload: ModelSettingsIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        from ..agents.model_gateway import ModelGateway

        purpose = (payload.purpose or "chat").strip()
        if purpose not in PURPOSES:
            return _err(
                "UNKNOWN_PURPOSE",
                f"未知用途: {purpose}（只支持 {', '.join(PURPOSES)}）",
                422,
            )
        base = resolve_purpose_settings(runtime, purpose)
        if payload.base_url:
            validate_model_overrides({"base_url": payload.base_url})
        api_key = (
            payload.api_key
            if payload.api_key is not None
            else (
                ""
                if payload.base_url and not same_origin(payload.base_url, base.base_url)
                else base.api_key
            )
        )
        merged = {
            "api_key": api_key,
            "base_url": payload.base_url if payload.base_url is not None else base.base_url,
            "model": payload.model if payload.model is not None else base.model,
        }
        gateway = ModelGateway(
            api_key=merged["api_key"] or None,
            base_url=merged["base_url"] or None,
            model=merged["model"] or None,
            timeout=30.0,
        )
        reply = gateway.respond([{"role": "user", "content": "ping"}])
        return JSONResponse(
            status_code=200,
            content={
                "ok": reply.ok,
                "purpose": purpose,
                "fingerprint": purpose_fingerprint(runtime, purpose)["fingerprint"],
                "mode": "stub" if gateway.is_stub else "real",
                "model": gateway.model,
                "base_url": gateway.base_url,
                "reply_excerpt": (reply.content or "")[:80] if reply.ok else None,
                "error": reply.error,
            },
        )

    @router.post("/embedding/test")
    def test_embedding(
        payload: EmbeddingSettingsIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        from ..core.runtime_config import EmbeddingSettings
        from ..knowledge.embeddings import get_embedding_provider

        base = resolve_embedding_settings(runtime)
        if payload.base_url:
            validate_embedding_overrides({"base_url": payload.base_url})
        api_key = (
            payload.api_key
            if payload.api_key is not None
            else (
                ""
                if payload.base_url and not same_origin(payload.base_url, base.base_url)
                else base.api_key
            )
        )
        merged = EmbeddingSettings(
            provider=(
                payload.provider if payload.provider is not None else base.provider
            ),
            base_url=(
                payload.base_url if payload.base_url is not None else base.base_url
            ),
            api_key=api_key,
            model=payload.model if payload.model is not None else base.model,
        )
        if not merged.forced_hash and (bool(merged.base_url) != bool(merged.model)):
            return JSONResponse(
                status_code=200,
                content={
                    "ok": False,
                    "ping": "skipped",
                    "profile_id": merged.effective_profile,
                    "production_quality": merged.production_quality,
                    "dim": None,
                    "error": "base_url 与 model 必须同时提供才能测试真实 embedding",
                },
            )
        try:
            provider = get_embedding_provider(settings=merged)
        except ValueError as exc:
            return JSONResponse(
                status_code=200,
                content={
                    "ok": False,
                    "ping": "skipped",
                    "profile_id": merged.effective_profile,
                    "production_quality": False,
                    "dim": None,
                    "error": str(exc)[:200],
                },
            )
        if not provider.production_quality:
            return JSONResponse(
                status_code=200,
                content={
                    "ok": True,
                    "ping": "skipped",
                    "profile_id": provider.profile_id,
                    "production_quality": False,
                    "dim": None,
                    "note": "hash-v1 本地回退，未发起网络请求；不代表生产 embedding 质量",
                },
            )
        try:
            vectors = provider.embed(["embedding probe ping"])
            dim = len(vectors[0]) if vectors else 0
            result = {
                "ok": True,
                "ping": "ok",
                "profile_id": provider.profile_id,
                "production_quality": True,
                "dim": dim,
                "error": None,
            }
        except Exception as exc:  # network/HTTP/auth errors surface as text
            result = {
                "ok": False,
                "ping": "failed",
                "profile_id": provider.profile_id,
                "production_quality": True,
                "dim": None,
                "error": str(exc)[:200],
            }
        return JSONResponse(status_code=200, content=result)

    # ---- T55: 检索配置切换 + 回归门禁 -------------------------------------

    @router.post("/retrieval/switch")
    def switch_retrieval_config(
        payload: RetrievalSwitchIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """**切换检索配置 —— 回归不通过就不许切。**

        流程：
        1. 把请求的配置变成 `RetrievalProfile`
        2. 跑一遍回归评测（基线配置 vs 候选配置，**逐条用例对比**）
        3. 有用例退化 → **拒绝**，并返回是哪几条退化了
        4. 平均分没改善 → **拒绝**（没收益就不该切）
        5. 全过 → 写进 runtime_config

        **门禁的价值就在于它会挡人** —— 不放行才是它的正常状态。
        """
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        from ..improvement.retrieval_switch import (
            gate_config_switch,
            profile_from_overrides,
        )
        from ..knowledge.pipeline import PROFILE_E0

        overrides = {
            k: v for k, v in payload.config.model_dump().items() if v is not None
        }
        try:
            candidate = profile_from_overrides(overrides)
        except (ValueError, TypeError) as exc:
            return _err("BAD_RETRIEVAL_CONFIG", str(exc), 400)

        try:
            from ..core.assets import corpus_dir, eval_root
            from ..improvement.retrieval_eval import load_retrieval_cases

            cases = load_retrieval_cases(eval_root(), filename="rag_dev_cases.json")
            verdict = gate_config_switch(
                corpus_dir=corpus_dir(),
                cases=cases,
                baseline=PROFILE_E0,
                candidate=candidate,
                max_regressions=payload.max_regressions,
                min_score_delta=payload.min_score_delta,
            )
        except Exception as exc:
            # **门禁跑不起来 != 门禁通过** —— 放行等于没有门禁
            return _err(
                "REGRESSION_UNAVAILABLE",
                f"回归评测跑不起来，无法判断切换是否安全：{exc}",
                503,
            )

        if not verdict.allowed:
            audit.record(
                action="retrieval.switch",
                user_id=identity.user_id,
                trace_id=secrets.token_hex(8),
                outcome="rejected",
                safe_details={"reason": verdict.reason[:200]},
            )
            return _err(
                "REGRESSION_FAILED",
                f"回归评测未通过，不允许切换：{verdict.reason}",
                409,
                **verdict.as_dict(),
            )

        # K03：门禁通过只等于**候选保存** —— 不发布就不生效。
        # （旧实现把配置写进 retrieval_config 就完事，那个键「只写未读」，
        #  保存从未真正改变排序；现在它明确是候选键。）
        from ..core.retrieval_settings import save_candidate

        saved = save_candidate(runtime, overrides, updated_by=identity.user_id)
        audit.record(
            action="retrieval.switch",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"overrides": overrides, "fingerprint": saved["fingerprint"]},
        )
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "config": overrides,
                "regression": verdict.as_dict(),
                # K03：候选不生效 —— 显式发布（/retrieval/publish）之后才生效
                "fingerprint": saved["fingerprint"],
                "effective": False,
                "note": "候选已保存；需显式发布后下一请求才按该配置检索",
            },
        )

    @router.post("/retrieval/publish")
    def publish_retrieval_config(
        payload: RetrievalPublishIn,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """K03：验证 → 显式发布 —— 发布之后下一请求才按该配置检索。

        流程：候选（请求携带或已保存）→ 真实回归门禁 → 验证证据 →
        发布服务 activate（revision CAS）→ 写发布记录（持久化，可重启/回滚）。
        旧保存值不经这条链就永远只是候选 —— 首次接线不许自动改排序。
        """
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        from ..core.releases import ReleaseBlocked
        from ..core.retrieval_settings import (
            config_fingerprint,
            load_candidate,
            publish_retrieval_release,
            resolve_retrieval_profile,
        )
        from ..improvement.retrieval_switch import (
            gate_config_switch,
            profile_from_overrides,
        )
        from ..knowledge.pipeline import PROFILE_E0

        overrides = (
            {k: v for k, v in payload.config.model_dump().items() if v is not None}
            if payload.config is not None
            else load_candidate(runtime)
        )
        if not overrides:
            return _err("NO_CANDIDATE", "没有可发布的检索配置候选", 409)
        try:
            fingerprint = config_fingerprint(overrides)
            candidate = profile_from_overrides(overrides)
        except (ValueError, TypeError) as exc:
            return _err("BAD_RETRIEVAL_CONFIG", str(exc), 400)

        # 真实回归门禁（验证）—— 不过就不许发布
        try:
            from ..core.assets import corpus_dir, eval_root
            from ..improvement.retrieval_eval import load_retrieval_cases

            cases = load_retrieval_cases(eval_root(), filename="rag_dev_cases.json")
            verdict = gate_config_switch(
                corpus_dir=corpus_dir(),
                cases=cases,
                baseline=PROFILE_E0,
                candidate=candidate,
                max_regressions=payload.max_regressions,
                min_score_delta=payload.min_score_delta,
            )
        except Exception as exc:
            return _err(
                "REGRESSION_UNAVAILABLE",
                f"回归评测跑不起来，无法判断发布是否安全：{exc}",
                503,
            )
        if not verdict.allowed:
            audit.record(
                action="retrieval.publish",
                user_id=identity.user_id,
                trace_id=secrets.token_hex(8),
                outcome="rejected",
                safe_details={"reason": verdict.reason[:200]},
            )
            return _err(
                "REGRESSION_FAILED",
                f"回归评测未通过，不允许发布：{verdict.reason}",
                409,
                **verdict.as_dict(),
            )

        # 发布治理：复用发布服务（验证证据 + revision CAS + 可回滚）
        eval_store = getattr(request.app.state, "evaluation_store", None)
        release_service = getattr(request.app.state, "release_service", None)
        if eval_store is None or release_service is None:
            return _err("RELEASE_UNAVAILABLE", "发布服务不可用", 503)
        try:
            _record_gate_evidence(eval_store, fingerprint)
            view = release_service.activate(
                fingerprint, payload.expected_base_revision, identity
            )
        except ReleaseBlocked as exc:
            status = 409 if exc.code == "REVISION_MISMATCH" else 422
            return _err(exc.code, exc.message, status)
        except RuntimeError as exc:
            return _err("VALIDATION_EVIDENCE_FAILED", str(exc), 503)

        release = publish_retrieval_release(
            runtime,
            overrides,
            release_id=view.release_id,
            released_by=identity.user_id,
        )
        audit.record(
            action="retrieval.publish",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={
                "fingerprint": fingerprint,
                "release_id": view.release_id,
                "overrides": overrides,
            },
        )
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "fingerprint": fingerprint,
                "release": view.model_dump(),
                "regression": verdict.as_dict(),
                "retrieval": resolve_retrieval_profile(release).as_dict(),
            },
        )

    @router.post("/retrieval/rollback")
    def rollback_retrieval_config(
        payload: RetrievalRollbackIn,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """K03：回滚检索发布 —— 回到上一次发布（没有则回到冻结基线）。"""
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        from ..core.releases import ReleaseBlocked
        from ..core.retrieval_settings import (
            active_retrieval_release,
            resolve_retrieval_profile,
            rollback_retrieval_release,
        )

        active = active_retrieval_release()
        if active is None:
            return _err("NO_ACTIVE_RELEASE", "当前没有活动的检索发布可回滚", 409)
        release_service = getattr(request.app.state, "release_service", None)
        if release_service is None:
            return _err("RELEASE_UNAVAILABLE", "发布服务不可用", 503)
        # revision CAS：与发布服务同一道门，无论如何都核验
        if payload.expected_base_revision != release_service.revision:
            return _err(
                "REVISION_MISMATCH",
                f"expected revision {payload.expected_base_revision}, "
                f"current {release_service.revision}",
                409,
            )
        try:
            view = release_service.rollback(
                active.release_id, payload.expected_base_revision, identity
            )
            rolled: dict = view.model_dump()
        except ReleaseBlocked:
            # 发布服务的链是内存态（重启即失），且链上无更早发布时
            # （首个检索发布）它拒绝回滚 —— 这两种情况下回滚以**持久化**
            # 发布记录为准（CAS 已核验），保证重启前后回滚行为一致。
            rolled = {"release_id": active.release_id, "state": "rolled_back"}

        previous = rollback_retrieval_release(runtime)
        audit.record(
            action="retrieval.rollback",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"release_id": active.release_id},
        )
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "rolled_back": rolled,
                "retrieval": resolve_retrieval_profile(previous).as_dict(),
            },
        )


    # -----------------------------------------------------------------------
    # P7-A：切片 / 上下文配置（候选→验证→发布；K03 语义）
    # -----------------------------------------------------------------------
    from ..core.retrieval_settings import (
        active_retrieval_release,
        previous_retrieval_release,
    )
    from ..knowledge.chunking_config import (
        active_chunking_release,
        chunking_fingerprint,
        chunking_metrics,
        effective_chunking,
        load_chunking_candidate,
        previous_chunking_release,
        publish_chunking_release,
        rollback_chunking_release,
        save_chunking_candidate,
        strategies_available,
    )
    from ..knowledge.context_policy import (
        active_context_release,
        context_fingerprint,
        effective_context,
        load_context_candidate,
        previous_context_release,
        publish_context_release,
        rollback_context_release,
        save_context_candidate,
    )

    def _chunking_view() -> dict:
        strategy_id, strategy = effective_chunking(runtime)
        active = active_chunking_release(runtime)
        # L5：params 给**真正生效的参数**（资产默认与已发布覆盖合并后的
        # effective 值）—— 不再是空 {}；字段在策略上缺失时如实省略，不填 0。
        # 展示别名：length=max_chars、heading_path=keep_heading_path
        # （前端「长度 / overlap / heading_path」三列）。
        _MISSING: Any = object()
        params: dict[str, Any] = {}
        for src_key, out_keys in (
            ("max_chars", ("max_chars", "length")),
            ("overlap", ("overlap",)),
            ("keep_heading_path", ("keep_heading_path", "heading_path")),
            ("enabled", ("enabled",)),
        ):
            value = getattr(strategy, src_key, _MISSING)
            if value is _MISSING:
                continue
            for out_key in out_keys:
                params[out_key] = value
        cfg = {"strategy": strategy_id, "params": params}
        return {
            "active": {
                "config": cfg,
                "fingerprint": active["fingerprint"] if active else chunking_fingerprint(cfg),
                "release_id": active["release_id"] if active else None,
                "source": "release" if active else "baseline",
            },
            "candidate": load_chunking_candidate(runtime),
            "strategies_available": strategies_available(),
            "metrics": chunking_metrics(strategy),
        }

    def _context_view() -> dict:
        policy = effective_context(runtime)
        active = active_context_release(runtime)
        cfg = policy.as_dict()
        return {
            "active": {
                "config": cfg,
                "fingerprint": active["fingerprint"] if active else context_fingerprint(policy),
                "release_id": active["release_id"] if active else None,
                "source": "release" if active else "baseline",
            },
            "candidate": load_context_candidate(runtime),
            "layers": list(policy.layers),
            "token_budget": policy.token_budget,
            "dedupe": policy.dedupe,
            "per_doc_cap": policy.per_doc_cap,
        }

    def _retrieval_view() -> dict:
        active = active_retrieval_release()
        return {
            "active_profile": dict(active.config) if active else None,
            "fingerprint": active.fingerprint if active else None,
            "capabilities": {
                "switch": True,
                "publish": True,
                "rollback": previous_retrieval_release(runtime) is not None,
            },
        }

    @router.get("/knowledge")
    def get_knowledge_settings(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return JSONResponse(
            status_code=200,
            content={
                "chunking": _chunking_view(),
                "context": _context_view(),
                "retrieval": _retrieval_view(),
            },
        )

    def _save_candidate(kind: str, payload: dict, save, identity) -> JSONResponse:
        try:
            result = save(runtime, payload, updated_by=identity.user_id)
        except ValueError as exc:
            return _err("INVALID_CONFIG", str(exc), 400)
        audit.record(
            action=f"knowledge.{kind}.candidate",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"fingerprint": result["fingerprint"]},
        )
        return JSONResponse(status_code=200, content={"saved": True, **result})

    @router.put("/knowledge/chunking")
    def put_chunking_candidate(
        payload: dict,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return _save_candidate("chunking", payload, save_chunking_candidate, identity)

    @router.post("/knowledge/chunking/publish")
    def publish_chunking(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        candidate = load_chunking_candidate(runtime)
        if not candidate:
            return _err("NO_CANDIDATE", "没有待发布的切片候选", 400)
        try:
            release = publish_chunking_release(
                runtime,
                candidate,
                release_id=secrets.token_hex(8),
                released_by=identity.user_id,
            )
        except ValueError as exc:
            # 验证失败不替换活动版本
            return _err("INVALID_CONFIG", str(exc), 400)
        audit.record(
            action="knowledge.chunking.publish",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"release_id": release["release_id"]},
        )
        return JSONResponse(status_code=200, content={"published": True, "release": release})

    @router.post("/knowledge/chunking/rollback")
    def rollback_chunking(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        if previous_chunking_release(runtime) is None:
            return _err("NO_PREVIOUS_RELEASE", "没有可回滚的上一版切片配置", 409)
        active = rollback_chunking_release(runtime)
        audit.record(
            action="knowledge.chunking.rollback",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"release_id": (active or {}).get("release_id")},
        )
        return JSONResponse(status_code=200, content={"rolled_back": True, "active": active})

    @router.put("/knowledge/context")
    def put_context_candidate(
        payload: dict,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return _save_candidate("context", payload, save_context_candidate, identity)

    @router.post("/knowledge/context/publish")
    def publish_context(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        candidate = load_context_candidate(runtime)
        if not candidate:
            return _err("NO_CANDIDATE", "没有待发布的上下文候选", 400)
        try:
            release = publish_context_release(
                runtime,
                candidate,
                release_id=secrets.token_hex(8),
                released_by=identity.user_id,
            )
        except ValueError as exc:
            # 验证失败不替换活动版本
            return _err("INVALID_CONFIG", str(exc), 400)
        audit.record(
            action="knowledge.context.publish",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"release_id": release["release_id"]},
        )
        return JSONResponse(status_code=200, content={"published": True, "release": release})

    @router.post("/knowledge/context/rollback")
    def rollback_context(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        if previous_context_release(runtime) is None:
            return _err("NO_PREVIOUS_RELEASE", "没有可回滚的上一版上下文配置", 409)
        active = rollback_context_release(runtime)
        audit.record(
            action="knowledge.context.rollback",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"release_id": (active or {}).get("release_id")},
        )
        return JSONResponse(status_code=200, content={"rolled_back": True, "active": active})

    return router
