"""Auth routes: login/logout/me with HttpOnly session + CSRF (T02)."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Cookie, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..core.audit import AuditLog
from ..core.identity import AccountStore

SESSION_COOKIE = "session"


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=48)
    password: str = Field(min_length=1, max_length=200)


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


def build_auth_router(store: AccountStore, audit: AuditLog) -> APIRouter:
    router = APIRouter(tags=["auth"])

    @router.post("/api/auth/login")
    def login(payload: LoginRequest) -> JSONResponse:
        identity = store.verify_login(payload.username, payload.password)
        if identity is None:
            audit.record(
                action="auth.login",
                user_id=payload.username,
                trace_id=secrets.token_hex(8),
                outcome="failed",
            )
            return _err("INVALID_CREDENTIALS", "用户名或密码错误", 401)

        session = store.create_session(identity)
        audit.record(
            action="auth.login",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
        )
        resp = JSONResponse(
            status_code=200,
            content={
                "user_id": identity.user_id,
                "csrf_token": session.csrf_token,
                "capabilities": sorted(identity.capabilities),
                "data_scopes": sorted(identity.data_scopes),
                "doc_scopes": sorted(identity.doc_scopes),
            },
        )
        resp.set_cookie(
            key=SESSION_COOKIE,
            value=session.session_id,
            httponly=True,
            samesite="lax",
            max_age=3600 * 8,
        )
        return resp

    @router.post("/api/auth/logout")
    def logout(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        sess = store.get_session(session)
        if (
            not sess
            or not x_csrf_token
            or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
        ):
            return _err("CSRF_FAILED", "CSRF 校验失败", 403)
        store.revoke_session(session)
        audit.record(
            action="auth.logout",
            user_id=sess.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
        )
        resp = JSONResponse(status_code=200, content={"ok": True})
        resp.delete_cookie(SESSION_COOKIE)
        return resp

    @router.get("/api/me")
    def me(session: str | None = Cookie(default=None, alias=SESSION_COOKIE)) -> JSONResponse:
        identity = store.identity_for_session(session)
        if identity is None:
            return _err("UNAUTHORIZED", "未登录或会话已失效", 401)
        sess = store.get_session(session)
        assert sess is not None
        return JSONResponse(
            status_code=200,
            content={
                "user_id": identity.user_id,
                "capabilities": sorted(identity.capabilities),
                "data_scopes": sorted(identity.data_scopes),
                "doc_scopes": sorted(identity.doc_scopes),
                "grant_revision": identity.grant_revision,
                "csrf_token": sess.csrf_token,
            },
        )

    return router
