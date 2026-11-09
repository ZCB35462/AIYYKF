"""Runs API rejection boundary (T02); full run loop is T04."""

from __future__ import annotations

import secrets
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Cookie, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..core.audit import AuditLog
from ..core.history_access import parse_thread_access, require_thread_access
from ..core.identity import AccessDenied, AccountStore, Identity, authorize

SESSION_COOKIE = "session"
REAUTH_PLACEHOLDER = "历史需要重新核验"


def _current_action(thread: dict, identity: Identity) -> str:
    """运行视图只对可核验历史展示问题前缀；旧/缺依赖记录统一提示重新核验，
    不泄露 question 前 40 字（M0-P01 Review Focus #2）。"""
    try:
        require_thread_access(parse_thread_access(thread.get("access_json")), identity)
    except AccessDenied:
        return REAUTH_PLACEHOLDER
    return (thread.get("question") or "")[:40]


class CreateRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace: Literal["analysis", "knowledge"]
    message: str
    client_request_id: str
    thread_id: str | None = None
    conditions: dict[str, Any] | None = None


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


def build_runs_router(store: AccountStore, audit: AuditLog) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["runs"])
    runs: dict[str, dict[str, Any]] = {}

    def _identity(session: str | None):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        return identity

    @router.post("/runs", status_code=202)
    def create_run(
        payload: CreateRunRequest,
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
            authorize(identity, "run_analysis")
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        run_id = str(uuid.uuid4())
        record = {
            "run_id": run_id,
            "thread_id": payload.thread_id or f"th-{payload.client_request_id}",
            "workspace": payload.workspace,
            "state": "running",
            "current_action": "accepted",
            "result_id": None,
            "release_id": None,
            "trace_id": secrets.token_hex(8),
            "revision": 1,
            "owner_user_id": identity.user_id,
        }
        runs[run_id] = record
        audit.record(
            action="runs.create",
            user_id=identity.user_id,
            trace_id=record["trace_id"],
            outcome="accepted",
            safe_details={"workspace": payload.workspace},
        )
        return JSONResponse(
            status_code=202,
            content={k: v for k, v in record.items() if k != "owner_user_id"},
        )

    @router.get("/runs")
    def list_runs(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """本人运行记录（图12）：与问答记录同源（threads 表），新→旧。"""
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)
        rows = store.list_threads(identity.user_id, limit=30)
        runs_view = [
            {
                "run_id": r["thread_id"],
                "workspace": r["workspace"],
                "state": r["state"] or "completed",
                "current_action": _current_action(r, identity),
                "created_at": r.get("created_at"),
                "dataset_id": r.get("dataset_id", ""),
            }
            for r in rows
        ]
        return JSONResponse(status_code=200, content={"runs": runs_view})

    @router.get("/runs/{run_id}")
    def get_run(
        run_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)

        record = runs.get(run_id)
        if record is None or record["owner_user_id"] != identity.user_id:
            # 持久回退：threads 表同源记录（ask 产生）
            th = store.get_thread(run_id, identity.user_id)
            if th is not None:
                return JSONResponse(
                    status_code=200,
                    content={
                        "run_id": th["thread_id"],
                        "thread_id": th["thread_id"],
                        "workspace": th["workspace"],
                        "state": th["state"] or "completed",
                        "current_action": _current_action(th, identity),
                        "trace_id": th["thread_id"],
                        "revision": 1,
                        "result_id": None,
                        "release_id": None,
                        "dataset_id": th.get("dataset_id", ""),
                        "created_at": th.get("created_at"),
                    },
                )
        if record is None or record["owner_user_id"] != identity.user_id:
            # Cross-user and missing both return 404 — no existence leak.
            return _err("NOT_FOUND", "run 不存在", 404)
        return JSONResponse(
            status_code=200,
            content={k: v for k, v in record.items() if k != "owner_user_id"},
        )

    return router
