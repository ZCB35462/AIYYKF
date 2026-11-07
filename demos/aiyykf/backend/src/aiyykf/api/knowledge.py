"""Knowledge HTTP API: policy ask with citations (T-knowledge-ask)."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Cookie, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..core.audit import AuditLog
from ..core.identity import AccessDenied, AccountStore
from ..knowledge.answer import answer_policy_question

SESSION_COOKIE = "session"


class KnowledgeAskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    as_of: str | None = None
    event: str | None = None
    use_real_model: bool | None = None


class KnowledgeProcedureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    # same trichotomy as /api/analysis/ask: omitted → resolved config,
    # False → force stub, True → force real (stub fallback reflected honestly)
    use_real_model: bool | None = None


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


def _default_corpus_dir() -> Path:
    # backend/src/aiyykf/api/knowledge.py → demos/aiyykf/assets/reviewed-corpus
    return Path(__file__).resolve().parents[4] / "assets" / "reviewed-corpus"


def build_knowledge_router(store: AccountStore, audit: AuditLog) -> APIRouter:
    router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

    def _identity(session: str | None):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        return identity

    def _corpus_dir(request: Request) -> Path:
        path = getattr(request.app.state, "corpus_dir", None)
        return Path(path) if path else _default_corpus_dir()

    @router.post("/ask")
    def ask(
        payload: KnowledgeAskIn,
        request: Request,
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

            question = (payload.question or "").strip()
            if not question:
                return _err("EMPTY_QUESTION", "问题不能为空", 400)

            from ..core.contracts import RequestContext
            from ..core.settings import Budget

            ctx = RequestContext(
                identity=identity,
                release_id=None,
                trace_id=secrets.token_hex(8),
                budget=Budget(),
            )
            from ..core.runtime_config import resolve_embedding_settings
            from ..agents.model_gateway import ModelGateway
            from ..core.runtime_config import resolve_model_settings
            from ..knowledge.embeddings import get_embedding_provider

            embedding = get_embedding_provider(
                settings=resolve_embedding_settings(
                    getattr(request.app.state, "runtime_config", None)
                )
            )
            if payload.use_real_model is False:
                gateway: ModelGateway | None = None  # explicit offline request
            else:
                gateway = ModelGateway(
                    **resolve_model_settings(
                        getattr(request.app.state, "runtime_config", None)
                    ).as_gateway_kwargs()
                )
            result = answer_policy_question(
                question,
                _corpus_dir(request),
                ctx,
                as_of=payload.as_of,
                event=payload.event,
                embedding_provider=embedding,
                model_gateway=gateway,
            )
            body: dict[str, Any] = {
                "answer": result["answer"],
                "citations": result["citations"],
                "retrieved": result["retrieved"],
                "mode": result["mode"],
                "contains_sql": False,
            }
            audit.record(
                action="knowledge.ask",
                user_id=identity.user_id,
                trace_id=ctx.trace_id,
                outcome=result["mode"],
                safe_details={"q_len": len(question)},
            )
            # 本人历史（/api/threads）：记录失败不影响问答主流程
            try:
                store.record_thread(
                    thread_id=ctx.trace_id,
                    user_id=identity.user_id,
                    workspace="knowledge",
                    title=question[:24],
                    question=question,
                    answer=result["answer"],
                    state=result["mode"],
                )
            except Exception:
                pass
            return JSONResponse(status_code=200, content=body)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

    @router.post("/procedure")
    def procedure(
        payload: KnowledgeProcedureIn,
        request: Request,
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

            question = (payload.question or "").strip()
            if not question:
                return _err("EMPTY_QUESTION", "问题不能为空", 400)

            from ..core.contracts import RequestContext
            from ..core.settings import Budget

            ctx = RequestContext(
                identity=identity,
                release_id=None,
                trace_id=secrets.token_hex(8),
                budget=Budget(),
            )
            from ..agents.model_gateway import ModelGateway
            from ..core.runtime_config import (
                resolve_embedding_settings,
                resolve_model_settings,
            )
            from ..knowledge.embeddings import get_embedding_provider
            from ..knowledge.procedure import extract_procedure

            embedding = get_embedding_provider(
                settings=resolve_embedding_settings(
                    getattr(request.app.state, "runtime_config", None)
                )
            )
            if payload.use_real_model is False:
                gateway: ModelGateway | None = None  # explicit offline request
            else:
                gateway = ModelGateway(
                    **resolve_model_settings(
                        getattr(request.app.state, "runtime_config", None)
                    ).as_gateway_kwargs()
                )
            result = extract_procedure(
                question,
                _corpus_dir(request),
                ctx,
                gateway=gateway,
                embedding_provider=embedding,
            )
            result["contains_sql"] = False
            audit.record(
                action="knowledge.procedure",
                user_id=identity.user_id,
                trace_id=ctx.trace_id,
                outcome=result["mode"],
                safe_details={"q_len": len(question)},
            )
            return JSONResponse(status_code=200, content=result)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

    return router
