"""Threads API（计划 /history）：本人问答会话列表与详情，按会话 Cookie 鉴权。

只有本人可见；他人 thread 一律 404（不泄露存在性）。记录写入发生在 ask 完成后，
写失败不影响问答主流程。
"""

from __future__ import annotations

import secrets

from pathlib import Path

from fastapi import APIRouter, Cookie, Request
from fastapi.responses import JSONResponse

from ..core.audit import AuditLog
from ..core.history_access import parse_thread_access, require_thread_access
from ..core.identity import AccountStore, AccessDenied, Identity, authorize

SESSION_COOKIE = "session"
REAUTH_PLACEHOLDER = "历史需要重新核验"


def _access_ok(thread: dict, identity: Identity) -> bool:
    """历史内容只有依赖可核验且权限未变时才可见；失败一律关闭。"""
    try:
        require_thread_access(parse_thread_access(thread.get("access_json")), identity)
    except AccessDenied:
        return False
    return True


def _public_thread(thread: dict) -> dict:
    return {k: v for k, v in thread.items() if k != "access_json"}


def _list_entry(thread: dict, identity: Identity) -> dict:
    entry = _public_thread(thread)
    if _access_ok(thread, identity):
        return entry
    # 未核验记录：隐藏标题与原问题，不返回旧内容，也不删除记录
    entry["title"] = REAUTH_PLACEHOLDER
    entry["question"] = ""
    entry["needs_reauth"] = True
    return entry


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
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)
        threads = store.list_threads(identity.user_id)
        entries = []
        from ..core.conversation_access import read_conversation
        for thread in threads:
            try:
                read_conversation(request.app, identity, thread["thread_id"])
            except (AccessDenied, KeyError, OSError, ValueError):
                entry = _public_thread(thread)
                entry.update(title=REAUTH_PLACEHOLDER, question="", needs_reauth=True)
            else:
                entry = _public_thread(thread)
            entries.append(entry)
        return JSONResponse(
            status_code=200,
            content={"threads": entries},
        )

    @router.post("/threads/{thread_id}/restore")
    def restore_thread(
        thread_id: str,
        request: Request,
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
        if not _readable(request, thread_id, identity):
            # 旧/缺依赖历史：409，响应不携带旧答案
            return _err("HISTORY_REAUTH_REQUIRED", "历史需要重新核验，请重新提问", 409)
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
            content={"thread": _public_thread(thread), "dataset_available": True},
        )

    @router.get("/threads/{thread_id}")
    def get_thread(
        thread_id: str,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)
        thread = store.get_thread(thread_id, identity.user_id)
        if thread is None:
            return _err("NOT_FOUND", "记录不存在", 404)
        if not _readable(request, thread_id, identity):
            # 旧/缺依赖历史：409，响应不携带旧答案
            return _err("HISTORY_REAUTH_REQUIRED", "历史需要重新核验，请重新提问", 409)
        return JSONResponse(status_code=200, content={"thread": _public_thread(thread)})

    def _readable(request, thread_id, identity):
        from ..core.conversation_access import read_conversation
        try:
            read_conversation(request.app, identity, thread_id)
        except (AccessDenied, KeyError, OSError, ValueError):
            return False
        return True

    @router.get("/threads/{thread_id}/messages")
    def messages(thread_id: str, request: Request, session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        from ..core.conversation_access import read_conversation
        try:
            identity = _identity(session)
            result = read_conversation(request.app, identity, thread_id)
            return JSONResponse(result)
        except KeyError:
            return _err("NOT_FOUND", "记录不存在", 404)
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401 if exc.code == "UNAUTHORIZED" else 409)

    @router.get("/results/{result_id}")
    def result(result_id: str, request: Request, session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        from ..core.conversation_access import read_conversation
        try:
            identity = _identity(session)
            thread_id = request.app.state.conversation_store.result_thread(result_id, identity)
            conversation = read_conversation(request.app, identity, thread_id)
            message = next(m for m in conversation["messages"] if m["result_id"] == result_id)
            return JSONResponse({"result_id": result_id, "result": message["result"]})
        except (KeyError, StopIteration):
            return _err("NOT_FOUND", "记录不存在", 404)
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401 if exc.code == "UNAUTHORIZED" else 409)

    return router
