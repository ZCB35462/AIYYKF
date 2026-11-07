"""Threads API（计划 /history）：本人问答会话列表与详情，按会话 Cookie 鉴权。

只有本人可见；他人 thread 一律 404（不泄露存在性）。记录写入发生在 ask 完成后，
写失败不影响问答主流程。
"""

from __future__ import annotations

import secrets

from pathlib import Path

from fastapi import APIRouter, Cookie
from fastapi.responses import JSONResponse

from ..core.audit import AuditLog
from ..core.identity import AccountStore, AccessDenied, authorize

SESSION_COOKIE = "session"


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


def build_threads_router(
    store: AccountStore,
    audit: AuditLog,
    root: Path,
    resolve_dataset,
) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["threads"])

    def _identity(session: str | None):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        return identity

    @router.get("/threads")
    def list_threads(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)
        threads = store.list_threads(identity.user_id)
        return JSONResponse(status_code=200, content={"threads": threads})

    @router.post("/threads/{thread_id}/restore")
    def restore_thread(
        thread_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """检查后恢复（图05/T04 诚实版）：服务端校验归属、能力与数据集在位，
        通过后返回历史快照供前端回填。完整 checkpoint 续跑属 T04 完整版。"""
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)
        thread = store.get_thread(thread_id, identity.user_id)
        if thread is None:
            return _err("NOT_FOUND", "记录不存在", 404)
        if thread["workspace"] == "analysis":
            try:
                authorize(identity, "run_analysis")
            except AccessDenied as exc:
                return _err(exc.code, exc.message, 403)
            dataset_id = thread.get("dataset_id") or ""
            if dataset_id:
                cur_db, cur_id = resolve_dataset()
                db = Path(root) / "var" / dataset_id / "business.sqlite"
                available = db.is_file() or (
                    dataset_id == cur_id and Path(cur_db).is_file()
                )
                if not available:
                    return _err(
                        "RESTORE_UNAVAILABLE",
                        "该记录绑定的数据集已不可用，无法恢复；请重新发起查询。",
                        409,
                    )
        audit.record(
            action="threads.restore",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"thread_id": thread_id},
        )
        return JSONResponse(
            status_code=200,
            content={"thread": thread, "dataset_available": True},
        )

    @router.get("/threads/{thread_id}")
    def get_thread(
        thread_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)
        thread = store.get_thread(thread_id, identity.user_id)
        if thread is None:
            return _err("NOT_FOUND", "记录不存在", 404)
        return JSONResponse(status_code=200, content={"thread": thread})

    return router
