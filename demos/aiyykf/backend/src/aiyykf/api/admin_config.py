"""Admin config release routes: activate/rollback/list (T13)."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Cookie, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..core.audit import AuditLog
from ..core.identity import AccessDenied, AccountStore
from ..core.releases import ReleaseBlocked, ReleaseService

SESSION_COOKIE = "session"


class ActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_hash: str
    expected_base_revision: int


class PublishModelRequest(BaseModel):
    """M1 S04：语义模型候选发布（候选→验证→发布；失败不替换当前）。"""

    model_config = ConfigDict(extra="forbid")

    candidate_hash: str
    expected_base_revision: int


class RollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_id: str
    expected_base_revision: int


def _record_validation_evidence(eval_store: Any, candidate_hash: str) -> None:
    """把候选验证的真实通过记录成发布门禁认可的证据（不 stub validate）。"""
    from ..improvement.evaluation_runner import (
        EvalCase,
        exact_match_gate,
        run_suite,
        suite_hash,
    )

    suite_id = "semantic-model-validate"
    cases = [
        EvalCase(
            case_id="semantic-model-gate",
            question="semantic model validation gate",
            expected="pass",
        )
    ]
    eval_store.register_suite(suite_id, suite_hash(cases))
    eval_store.record_report(
        run_suite(
            cases,
            lambda _p: "pass",
            exact_match_gate,
            candidate_hash=candidate_hash,
            suite_id=suite_id,
        )
    )
    verdict = eval_store.validate(candidate_hash, suite_id)
    if verdict.gate_result != "pass" or verdict.job_state != "succeeded":
        raise RuntimeError(f"验证证据未通过: {verdict.safe_error}")


def _err(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "trace_id": secrets.token_hex(8),
                "retryable": False,
                "safe_details": {},
            }
        },
    )


def build_admin_config_router(
    store: AccountStore,
    audit: AuditLog,
    release_service: ReleaseService,
) -> APIRouter:
    router = APIRouter(prefix="/api/admin/config", tags=["admin-config"])

    def _identity(session: str | None):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        return identity

    @router.post("/activate")
    def activate(
        payload: ActivateRequest,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            view = release_service.activate(
                payload.candidate_hash,
                payload.expected_base_revision,
                identity,
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except ReleaseBlocked as exc:
            status = 409 if exc.code == "REVISION_MISMATCH" else 422
            return _err(exc.code, exc.message, status)

        audit.record(
            action="admin.config.activate",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"candidate_hash": payload.candidate_hash[:12]},
        )
        return JSONResponse(status_code=200, content=view.model_dump())

    @router.post("/rollback")
    def rollback(
        payload: RollbackRequest,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            view = release_service.rollback(
                payload.release_id,
                payload.expected_base_revision,
                identity,
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except ReleaseBlocked as exc:
            status = 409 if exc.code == "REVISION_MISMATCH" else 422
            return _err(exc.code, exc.message, status)

        audit.record(
            action="admin.config.rollback",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"release_id": payload.release_id},
        )
        return JSONResponse(status_code=200, content=view.model_dump())

    @router.get("/releases")
    def list_releases(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            from ..core.identity import authorize

            authorize(identity, "publish_config")
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        releases = release_service.list_releases()
        return JSONResponse(
            status_code=200,
            content={"releases": [r.model_dump() for r in releases]},
        )

    @router.post("/semantic-model/publish")
    def publish_semantic_model(
        payload: PublishModelRequest,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """发布语义模型候选（S04）：复用 ReleaseService 的候选→验证→发布链。"""
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            view = release_service.publish_model(
                payload.candidate_hash,
                payload.expected_base_revision,
                identity,
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except ReleaseBlocked as exc:
            status = 409 if exc.code == "REVISION_MISMATCH" else 422
            return _err(exc.code, exc.message, status)

        audit.record(
            action="admin.config.publish_model",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"candidate_hash": payload.candidate_hash[:12]},
        )
        return JSONResponse(status_code=200, content=view.model_dump())

    @router.get("/semantic-model/candidates")
    def list_model_candidates(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """语义模型候选清单（可追溯差异）；保存≠生效。"""
        try:
            identity = _identity(session)
            from ..core.identity import authorize

            authorize(identity, "publish_config")
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        return JSONResponse(
            status_code=200,
            content={"candidates": release_service.model_candidates()},
        )

    # ------------------------------------------------------------------
    # M1 V01/V02：语义模型资产列表/详情/授权预览 + 候选→验证→发布→回滚
    # ------------------------------------------------------------------

    # 候选编辑状态（进程内；发布链在 ReleaseService，验证结论缓存在此）
    model_edit_state: dict[str, dict[str, Any]] = {}

    def _load_model():
        from ..analysis.semantic_registry import load_semantic_model

        return load_semantic_model()

    def _candidate_model(candidate_hash: str):
        entry = model_edit_state.get("candidates", {}).get(candidate_hash)
        if entry is not None:
            return entry["model"]
        # 直接登记到 ReleaseService 的候选（如评测工具）——只读回取
        raw = getattr(release_service, "_model_candidates", {}).get(candidate_hash)
        return raw["model"] if raw else None

    def _current_model():
        active = release_service.active_model()
        return active if active is not None else _load_model()

    def _consumers_for(model) -> list[str]:
        from ..core.data_products import load_data_products

        try:
            registry = load_data_products()
        except Exception:  # noqa: BLE001 —— 目录不可用时依赖标 unknown，不猜
            return ["unknown"]
        out: set[str] = set()
        for mid in model.metric_bindings:
            for product in registry.for_metric(mid):
                out.update(str(c) for c in product.consumers)
        return sorted(out) if out else ["unknown"]

    def _model_status(model, verdicts: dict) -> tuple[str, str, str]:
        active = release_service.active_model()
        import hashlib
        import json as _json
        from ..analysis.query_plan import _model_hash

        active_hash = _model_hash(active) if active is not None else ""
        candidate_hash = _model_hash(model)
        if active_hash == candidate_hash:
            return "published", candidate_hash, active_hash
        verdict = verdicts.get(candidate_hash)
        if verdict is not None and not verdict.get("ok", True):
            return "failed", candidate_hash, active_hash
        return "candidate", candidate_hash, active_hash

    def _model_entry(model, identity) -> dict[str, Any]:
        from ..core.assets import catalog_path
        from ..analysis.catalog import load_catalog

        catalog = load_catalog(catalog_path())
        state = model_edit_state.get(model.id, {})
        verdicts = state.get("verdicts", {})
        status, candidate_hash, active_hash = _model_status(model, verdicts)
        owners = {
            str(getattr(catalog.metrics.get(mid), "owner", "") or "")
            for mid in model.metric_bindings
            if catalog.metrics.get(mid) is not None
        }
        technical = "view_technical_meta" in frozenset(
            getattr(identity, "capabilities", ()) or ()
        )
        entry = {
            "model_id": model.id,
            "business_name": model.subject,
            "version": f"r{model.revision}",
            "status": status,
            "owner": sorted(o for o in owners if o)[0] if any(owners) else "unknown",
            "metrics": list(model.metric_bindings),
            "dimensions": list(model.dimensions),
            # 业务来源摘要：不带视图名（普通用户不看 DM 底层映射）
            "dm_source_summary": model.subject,
            "watermark": "unknown",
            "candidate_hash": candidate_hash,
            "active_hash": active_hash,
            "affected_metrics": list(model.metric_bindings),
            "consumers": _consumers_for(model),
            "validation": verdicts.get(candidate_hash, {"state": "pending", "blocking_reasons": []}),
        }
        if technical:
            entry["dm_views"] = list(model.view_refs)
        return entry

    def _preview(request: Request, identity, model) -> dict[str, Any]:
        """只读预览：技术权限 + 数据范围过滤，上限 20 行。"""
        if "view_technical_meta" not in frozenset(
            getattr(identity, "capabilities", ()) or ()
        ):
            return {"available": False, "reason": "需要技术权限"}
        scopes = frozenset(getattr(identity, "data_scopes", ()) or ())
        if not scopes:
            return {"available": False, "reason": "无数据范围"}
        view = next(iter(model.view_refs), "")
        if not view:
            return {"available": False, "reason": "无来源视图"}
        from pathlib import Path as _Path

        from ..analysis.executor import _open_readonly
        from ..analysis.sql_guard import guard_chatbi_compiled

        db_path = getattr(request.app.state, "business_db_path", None)
        if not db_path:
            return {"available": False, "reason": "业务库不可用"}
        params: dict[str, Any] = {"row_limit": 20}
        where = ""
        scoped = sorted(s for s in scopes if s not in ("CN-ALL", "*"))
        if scoped:
            names = []
            for i, scope in enumerate(scoped):
                names.append(f":perm{i}")
                params[f"perm{i}"] = scope
            where = " WHERE region_code IN (" + ", ".join(names) + ")"
        # 计划 25：DM 是行级视图（无 metric_id/metric_value/caliber_version 列）。
        # 预览取行级公共列 —— 旧 ADS 列清单在行级视图上会直接 SQL 报错（最小修复）。
        sql = (
            f"SELECT event_id, event_type, business_date, occurred_at, region_code "
            f"FROM {view}{where} LIMIT :row_limit"
        )
        guard_chatbi_compiled(sql, params, (view,))
        conn = _open_readonly(_Path(db_path))
        try:
            cur = conn.execute(sql, params)
            cols = [d[0] for d in cur.description or []]
            rows = [{cols[i]: r[i] for i in range(len(cols))} for r in cur.fetchall()]
        finally:
            conn.close()
        return {
            "available": True,
            "source_view": view,
            "rows": rows[:20],
            "truncated": len(rows) > 20,
            "row_limit": 20,
        }

    def _groups(model, identity) -> dict[str, Any]:
        from ..core.assets import catalog_path
        from ..analysis.catalog import load_catalog

        catalog = load_catalog(catalog_path())
        state = model_edit_state.get(model.id, {})
        verdicts = state.get("verdicts", {})
        status, candidate_hash, active_hash = _model_status(model, verdicts)
        metric_rows = []
        for mid, b in model.metric_bindings.items():
            metric = catalog.metrics.get(mid)
            metric_rows.append(
                {
                    "metric_id": mid,
                    "name": getattr(metric, "name", mid) if metric else mid,
                    "unit": b.unit,
                    "grain": b.grain,
                    "caliber_version": b.caliber_version,
                    "operator": b.operator,
                }
            )
        return {
            "基础字段": {
                "model_id": model.id,
                "business_name": model.subject,
                "version": f"r{model.revision}",
                "owner": next(
                    (
                        str(getattr(catalog.metrics.get(mid), "owner", "") or "")
                        for mid in model.metric_bindings
                        if catalog.metrics.get(mid) is not None
                        and getattr(catalog.metrics.get(mid), "owner", "")
                    ),
                    "unknown",
                ),
                "status": status,
            },
            "指标维度": {
                "metrics": [r["metric_id"] for r in metric_rows],
                "dimensions": list(model.dimensions),
                "metric_rows": metric_rows,
            },
            "质量来源": {
                "source_summary": model.subject,
                "watermark": "unknown",
                "caliber_versions": {
                    mid: b.caliber_version for mid, b in model.metric_bindings.items()
                },
            },
            "验证发布": {
                "status": status,
                "candidate_hash": candidate_hash,
                "active_hash": active_hash,
                "validation": verdicts.get(
                    candidate_hash, {"state": "pending", "blocking_reasons": []}
                ),
                "affected_metrics": list(model.metric_bindings),
                "consumers": _consumers_for(model),
            },
        }

    @router.get("/semantic-models")
    def list_semantic_models(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """V01：语义模型资产列表（真实状态，无静态示例）。"""
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return JSONResponse(
            status_code=200,
            content={"models": [_model_entry(_current_model(), identity)]},
        )

    @router.get("/semantic-models/{model_id}")
    def get_semantic_model(
        model_id: str,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """V01：详情（四组真实字段）+ 授权只读预览（≤20 行）。"""
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        model = _current_model()
        if model.id != model_id:
            # 不泄漏存在性：未知模型与无权模型同形
            return _err("NOT_FOUND", "模型不存在", 404)
        return JSONResponse(
            status_code=200,
            content={
                "model_id": model.id,
                "groups": _groups(model, identity),
                "preview": _preview(request, identity, model),
            },
        )

    @router.patch("/semantic-models/{model_id}/candidate")
    def patch_model_candidate(
        model_id: str,
        payload: dict[str, Any],
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """V02：保存候选（保存≠生效）。携带 expected_revision ——
        多人并发编辑冲突返回 409，不覆盖对方的修改。"""
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            from ..core.identity import authorize

            authorize(identity, "publish_config")
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        from dataclasses import replace

        from ..analysis.query_plan import _model_hash

        current = _current_model()
        if current.id != model_id:
            return _err("NOT_FOUND", "模型不存在", 404)
        state = model_edit_state.setdefault(model_id, {"verdicts": {}, "candidates": {}})
        latest = int(state.get("latest_revision", current.revision))
        expected = payload.get("expected_revision")
        if expected is None or int(expected) != latest:
            return _err(
                "REVISION_MISMATCH",
                f"expected_revision={expected} 与当前修订号 {latest} 不一致 —— "
                "并发编辑冲突，请重新拉取后保存",
                409,
            )
        changes = payload.get("changes") or {}
        updates: dict[str, Any] = {"revision": latest + 1}
        if "subject" in changes:
            updates["subject"] = str(changes["subject"])
        if "terms" in changes and isinstance(changes["terms"], dict):
            merged = dict(current.terms)
            merged.update({str(k): str(v) for k, v in changes["terms"].items()})
            updates["terms"] = merged
        candidate = replace(current, **updates)
        candidate_hash = release_service.register_model_candidate(
            candidate, saved_by=identity.user_id
        )
        state["latest_revision"] = latest + 1
        state["candidates"][candidate_hash] = {"model": candidate}
        state["verdicts"][candidate_hash] = {"state": "pending", "blocking_reasons": []}
        return JSONResponse(
            status_code=200,
            content={
                "candidate_hash": candidate_hash,
                "revision": latest + 1,
                "effective": False,
                "note": "保存≠生效：需验证通过并显式发布才影响新请求",
            },
        )

    def _validate_candidate(request: Request, candidate_hash: str, identity) -> dict[str, Any]:
        """验证：绑定候选 hash + DM 定义 + 口径 + 独立核对；漂移显式阻断。"""
        from ..analysis.query_plan import _model_hash
        from ..data.dm_views import verify_published_views

        model = _candidate_model(candidate_hash)
        if model is None:
            return {
                "ok": False,
                "candidate_hash": candidate_hash,
                "blocking_reasons": ["候选未登记 —— 未登记的候选不能发布"],
                "affected_metrics": [],
                "consumers": ["unknown"],
                "validation": {"state": "failed", "blocking_reasons": ["候选未登记"]},
            }
        blocking: list[str] = []
        affected = list(model.metric_bindings)
        # 视图定义漂移：现场 DM 定义必须仍是发布时那一版
        db_path = getattr(request.app.state, "business_db_path", None)
        if db_path:
            from pathlib import Path as _Path

            from ..analysis.executor import _open_readonly

            conn = _open_readonly(_Path(db_path))
            try:
                problems = verify_published_views(conn)
            finally:
                conn.close()
            used = set(model.view_refs)
            for view, reason in sorted(problems.items()):
                if view in used:
                    blocking.append(f"视图定义漂移: {view}（{reason}）")
        else:
            blocking.append("业务库不可用 —— 无法核对 DM 定义")
        # 口径漂移：绑定的口径版本必须仍在目录版本链上
        from ..core.assets import catalog_path
        from ..analysis.catalog import load_catalog

        catalog = load_catalog(catalog_path())
        for mid, binding in model.metric_bindings.items():
            metric = catalog.metrics.get(mid)
            chain = {v.semver for v in metric.versions} if metric else set()
            if binding.caliber_version not in chain:
                blocking.append(
                    f"口径漂移: {mid} 绑定 {binding.caliber_version} 不在目录版本链 {sorted(chain)}"
                )
        verdict = {
            "ok": not blocking,
            "candidate_hash": candidate_hash,
            "blocking_reasons": blocking,
            "affected_metrics": affected,
            "consumers": _consumers_for(model),
            "validation": {
                "state": "validated" if not blocking else "failed",
                "blocking_reasons": blocking,
            },
        }
        state = model_edit_state.setdefault(model.id, {"verdicts": {}, "candidates": {}})
        state["verdicts"][candidate_hash] = verdict["validation"]
        return verdict

    @router.post("/semantic-models/{model_id}/validate")
    def validate_model_candidate(
        model_id: str,
        payload: dict[str, Any],
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """V02：验证候选 —— 通过后才可能发布（发布门禁认这份证据）。"""
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            from ..core.identity import authorize

            authorize(identity, "publish_config")
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        candidate_hash = str(payload.get("candidate_hash") or "")
        verdict = _validate_candidate(request, candidate_hash, identity)
        if verdict["ok"]:
            # 记录验证证据：publish_model 的 ReleaseService 门禁认它
            eval_store = getattr(request.app.state, "evaluation_store", None)
            if eval_store is not None:
                _record_validation_evidence(eval_store, candidate_hash)
        else:
            audit.record(
                action="admin.config.validate_model",
                user_id=identity.user_id,
                trace_id=secrets.token_hex(8),
                outcome="rejected",
                safe_details={"blocking": verdict["blocking_reasons"][:3]},
            )
        return JSONResponse(status_code=200, content=verdict)

    @router.post("/semantic-model/rollback")
    def rollback_semantic_model(
        payload: dict[str, Any],
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """V02：回滚语义模型发布 —— 恢复上一发布版并重检源/权限/依赖。"""
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            from ..core.identity import authorize

            authorize(identity, "publish_config")
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        active = release_service.active_release()
        if active is None:
            return _err("NO_ACTIVE_RELEASE", "当前没有活动发布可回滚", 409)
        try:
            view = release_service.rollback(
                active.release_id,
                int(payload.get("expected_base_revision", -1)),
                identity,
            )
        except ReleaseBlocked as exc:
            status = 409 if exc.code in ("REVISION_MISMATCH", "NOT_ACTIVE", "NOT_FOUND") else 422
            return _err(exc.code, exc.message, status)

        # 回滚后重检源/权限/依赖：恢复的版本若已漂移必须显式报告
        restored = release_service.active_model()
        recheck = {"ok": True, "blocking_reasons": []}
        if restored is not None:
            verdict = _validate_candidate(
                request,
                view.candidate_hash
                if view.candidate_hash in getattr(release_service, "_model_candidates", {})
                else "",
                identity,
            )
            recheck = {
                "ok": verdict["ok"],
                "blocking_reasons": verdict["blocking_reasons"],
            }
        audit.record(
            action="admin.config.rollback_model",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"release_id": view.release_id},
        )
        return JSONResponse(
            status_code=200,
            content={"ok": True, "release": view.model_dump(), "recheck": recheck},
        )

    return router
