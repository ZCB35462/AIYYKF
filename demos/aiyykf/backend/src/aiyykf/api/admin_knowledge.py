"""H5：知识索引管理端点（重建 / 状态）——admin 鉴权 + CSRF。

- POST /api/admin/knowledge/reindex   —— 强制全量重建（清旧包残留），返回
  {chunks, points, fingerprint, duration_ms}
- GET  /api/admin/knowledge/index-status —— 当前/存档指纹、点块一致性、last_error

重建入口复用 knowledge.pipeline.ensure_index(force=True)：与启动自愈同一条
全量替换路径，门禁（KH-INDEX-001）不绕过，只把它变成「可自愈」。
"""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Cookie, Header, Request
from fastapi.responses import JSONResponse

from ..core.audit import AuditLog
from ..core.identity import AccessDenied, AccountStore, authorize

SESSION_COOKIE = "session"


def _err(code: str, message: str, status: int, **details: Any) -> JSONResponse:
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


def build_admin_knowledge_router(
    store: AccountStore,
    audit: AuditLog,
    runtime_config: Any,
) -> APIRouter:
    router = APIRouter(prefix="/api/admin/knowledge", tags=["admin-knowledge"])

    def _authorized(session: str | None, x_csrf_token: str | None):
        # 与 admin_settings/admin_enterprise 同一条鉴权链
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

    def _material(request: Request) -> dict[str, Any]:
        from ..knowledge.pipeline import _app_corpus_dir, build_index_material

        return build_index_material(_app_corpus_dir(request.app), runtime=runtime_config)

    def _provider():
        from ..core.runtime_config import resolve_embedding_settings
        from ..knowledge.embeddings import get_embedding_provider

        return get_embedding_provider(settings=resolve_embedding_settings(runtime_config))

    def _vector_store(request: Request):
        # 复用 api.knowledge 的解析（app.state.vector_store 注入点 + env）
        from .knowledge import _vector_store as resolve_store

        return resolve_store(request)

    def _fingerprint(material: dict[str, Any], provider: Any) -> str:
        from ..knowledge.pipeline import compute_index_fingerprint

        return compute_index_fingerprint(
            pack_id=material["pack_id"],
            docs=material["docs"],
            chunking_fp=material["chunking_fp"],
            embedding_profile=str(getattr(provider, "profile_id", "") or ""),
        )

    @router.get("/index-status")
    def index_status(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        from ..knowledge.pipeline import index_status as build_status

        material = _material(request)
        provider = _provider()
        status = build_status(
            chunks=material["chunks"],
            vector_store=_vector_store(request),
            runtime=runtime_config,
            fingerprint=_fingerprint(material, provider),
        )
        return JSONResponse(status_code=200, content=status)

    @router.post("/reindex")
    def reindex(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        import os

        from ..knowledge.pipeline import ensure_index

        material = _material(request)
        provider = _provider()
        timeout = float(os.environ.get("AIYYKF_INDEX_REBUILD_TIMEOUT_SECONDS") or 300)
        result = ensure_index(
            docs=material["docs"],
            chunks=material["chunks"],
            provider=provider,
            vector_store=_vector_store(request),
            runtime=runtime_config,
            pack_id=material["pack_id"],
            chunking_fp=material["chunking_fp"],
            timeout_seconds=timeout,
            force=True,
        )
        audit.record(
            action="knowledge.index.reindex",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success" if result.get("rebuilt") else "failed",
            safe_details={
                "fingerprint": result.get("fingerprint"),
                "chunks": result.get("chunks"),
                "points": result.get("points"),
            },
        )
        if not result.get("rebuilt"):
            return _err(
                "INDEX_REBUILD_FAILED",
                "索引重建失败，已记录 last_error；请检查向量库/嵌入服务后重试",
                500,
                last_error=result.get("last_error"),
            )
        return JSONResponse(
            status_code=200,
            content={
                "chunks": result["chunks"],
                "points": result["points"],
                "fingerprint": result["fingerprint"],
                "duration_ms": result["duration_ms"],
            },
        )

    return router
