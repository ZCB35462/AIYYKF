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

from fastapi import APIRouter, Cookie, Header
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
    validate_embedding_overrides,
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


class SettingsPutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: ModelSettingsIn | None = None
    embedding: EmbeddingSettingsIn | None = None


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


def _settings_view(runtime: RuntimeConfigStore) -> dict:
    model = resolve_model_settings(runtime)
    emb = resolve_embedding_settings(runtime)
    return {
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
    }


def build_admin_settings_router(
    store: AccountStore,
    audit: AuditLog,
    runtime: RuntimeConfigStore,
) -> APIRouter:
    router = APIRouter(prefix="/api/admin/settings", tags=["admin-settings"])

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

        base = resolve_model_settings(runtime)
        merged = {
            "api_key": payload.api_key if payload.api_key is not None else base.api_key,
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
        merged = EmbeddingSettings(
            provider=(
                payload.provider if payload.provider is not None else base.provider
            ),
            base_url=(
                payload.base_url if payload.base_url is not None else base.base_url
            ),
            api_key=(
                payload.api_key if payload.api_key is not None else base.api_key
            ),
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

        runtime.set(
            "retrieval_config",
            json.dumps(overrides, ensure_ascii=False, sort_keys=True),
            updated_by=identity.user_id,
        )
        audit.record(
            action="retrieval.switch",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"overrides": overrides},
        )
        return JSONResponse(
            status_code=200,
            content={"ok": True, "config": overrides, "regression": verdict.as_dict()},
        )

    return router
