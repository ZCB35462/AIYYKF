"""Admin config release routes: activate/rollback/list (T13)."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Cookie, Header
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


class RollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_id: str
    expected_base_revision: int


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

    return router
