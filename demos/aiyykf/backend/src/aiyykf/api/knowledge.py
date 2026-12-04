"""Knowledge HTTP API: policy ask with citations (T-knowledge-ask)."""

from __future__ import annotations

import os
import secrets
import re
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Cookie, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..core.audit import AuditLog, log_error_response
from ..agents.model_gateway import ModelGateway
from ..core.dependencies import get_model_gateway
from ..core.prompt_assets import prompt_fingerprint
from ..core.identity import AccessDenied, AccountStore
from ..knowledge.answer import answer_policy_question
from ..core.policy import policy_budget

SESSION_COOKIE = "session"


class KnowledgeAskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    thread_id: str | None = None
    as_of: date | None = None
    event: str | None = None
    use_real_model: bool | None = None


class KnowledgeProcedureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    # same trichotomy as /api/analysis/ask: omitted → resolved config,
    # False → force stub, True → force real (stub fallback reflected honestly)
    use_real_model: bool | None = None


def _err(code: str, message: str, status: int, **details: Any) -> JSONResponse:
    """错误响应。

    `**details` 放进 `safe_details` —— 只放**可安全展示**的内容
    （规则编号、理由），不放内部路径。返回前落服务端日志（含阻断项）。
    """
    body = {
        "error": {
            "code": code,
            "message": message,
            "trace_id": secrets.token_hex(8),
            "retryable": False,
            "safe_details": details,
        }
    }
    log_error_response(body)
    return JSONResponse(status_code=status, content=body)


def _default_corpus_dir() -> Path:
    # backend/src/aiyykf/api/knowledge.py → demos/aiyykf/assets/reviewed-corpus
    from ..core.assets import corpus_dir

    return corpus_dir()


def _qdrant_point_count(store) -> int | None:
    """读 Qdrant collection 的点数。读不到就返回 None（**测不到不等于 0**）。"""
    try:
        res = store._req("GET", f"/collections/{store.collection}")
    except Exception:
        return None
    result = res.get("result") or {}
    count = result.get("points_count")
    return int(count) if isinstance(count, int) else None


def _vector_store(request: Request):
    """Build the Qdrant vector store when one is reachable.

    The knowledge agent has two retrieval paths: BM25 (always available) and
    dense. The dense path needs an embedding provider *and* a vector store.
    Until now only the tests ever passed a vector store, so a running
    Qdrant container was never actually consulted — the dense ranking
    silently fell back to a local cosine over the same chunks.

    The store is optional by design: if Qdrant is unreachable the caller
    keeps the local cosine ranking, which is a correct (if smaller) result
    rather than an error.
    """
    from ..knowledge.vector import QdrantVectorStore
    from ..knowledge.publication_index import snapshot_marker, published_vector_store
    if getattr(request.app.state, 'knowledge_local_only', False):
        return None
    marker = snapshot_marker(request.app)
    if marker:
        return published_vector_store(request.app)

    override = getattr(request.app.state, "vector_store", None)
    if override is not None:
        return override

    host = os.environ.get("AIYYKF_QDRANT_HOST") or "127.0.0.1"
    port = int(os.environ.get("AIYYKF_QDRANT_PORT") or "6333")
    store = QdrantVectorStore(host=host, port=port)
    if not store.available():
        return None
    # A user's authorized/date-filtered subset must never replace the shared index.
    store.read_only = True
    try:
        store.versioned_keys = store.detect_versioned_keys()
    except Exception:
        # Reachability and key-schema discovery are separate probes.  Keep the
        # reachable store visible to the API wiring, but mark its key schema
        # unknown so retrieval can fall back instead of querying with the
        # wrong identity.
        store.versioned_keys = None
    return store


def build_knowledge_router(store: AccountStore, audit: AuditLog) -> APIRouter:
    router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

    def _identity(session: str | None):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        return identity

    def _publication(request: Request):
        """M2-O02：文档发布台账（懒加载；测试可注入 app.state.publication_store）。"""
        existing = getattr(request.app.state, "publication_store", None)
        if existing is not None:
            return existing
        from ..knowledge.publication import PublicationStore

        var = Path(store._db_path).parent
        pub = PublicationStore(
            db_path=var / "knowledge_publication.sqlite",
            active_dir=var / "active-corpus",
        )
        request.app.state.publication_store = pub
        return pub

    def _corpus_dir(request: Request) -> Path:
        # M2-O02：发布态优先 —— 活动快照（基线+已发布版本，原子切换）
        # 存在时问答从它读；否则回落基线语料（旧路径不变）。
        pub = getattr(request.app.state, "publication_store", None)
        if pub is not None:
            active = Path(pub.active_dir)
            if active.is_dir() and any(active.glob("*.md")):
                return active
        path = getattr(request.app.state, "corpus_dir", None)
        return Path(path) if path else _default_corpus_dir()

    def _health(request: Request):
        """跑一次知识库体检。

        **体检是问答的前置门禁** —— 语料脏了/切分坏了/索引漏建了，
        答出来的内容看着正常但不可信。
        """
        from ..knowledge.health import run_knowledge_health

        vector_store = _vector_store(request)
        point_count = None
        if vector_store is not None:
            try:
                point_count = _qdrant_point_count(vector_store)
            except Exception:
                point_count = None
        return run_knowledge_health(
            _corpus_dir(request),
            vector_point_count=point_count,
            bm25_index_size=None,
        )

    def _gate(request: Request) -> dict[str, Any] | None:
        """**体检门禁** —— 不过就拒答，不静默降级。

        返回 None 表示放行；返回 dict 表示该拒答。
        """
        override = getattr(request.app.state, "knowledge_health_gate", None)
        if override is not None:
            # 测试注入：可以是 False（跳过门禁）或一个预置的报告
            if override is False:
                return None
            report = override
        else:
            try:
                report = _health(request)
            except Exception as exc:
                # **体检跑不起来不等于体检通过** ——
                # 但也不能因此让整个问答不可用。
                # 这里报的是「体检不可用」，不是「体检不通过」。
                return {
                    "code": "HEALTH_UNAVAILABLE",
                    "message": f"知识库体检不可用：{exc}",
                    "blocking": [],
                }
        if report.ok:
            return None
        blocking = report.blocking_findings
        return {
            "code": "KNOWLEDGE_HEALTH_FAILED",
            "message": (
                f"知识库体检未通过（{len(blocking)} 条阻断级问题），已拒答以避免返回不可信内容"
            ),
            "blocking": [
                {"code": f.code, "name": f.name, "detail": f.detail,
                 "rationale": f.rationale}
                for f in blocking
            ],
        }

    @router.post("/ask")
    def ask(
        payload: KnowledgeAskIn,
        request: Request,
        gateway: ModelGateway = Depends(get_model_gateway),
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

            from ..core.conversation_access import read_conversation, history_messages, knowledge_access
            from ..core.question_intent import knowledge_boundary
            retrieval_question = question
            if payload.thread_id:
                try:
                    history = history_messages(read_conversation(request.app, identity, payload.thread_id, workspace="knowledge"))
                except KeyError:
                    return _err("NOT_FOUND", "记录不存在", 404)
                except AccessDenied as exc:
                    return _err(exc.code, exc.message, 409)
                previous = [m["content"][:500] for m in history if m["role"] == "user" and not knowledge_boundary(m["content"])][-3:]
                retrieval_question = "\n".join([*previous, question])

            boundary = knowledge_boundary(question) if identity.doc_scopes else None
            if boundary:
                from ..knowledge.library import consultation_date
                trace_id = secrets.token_hex(8)
                body = {'answer': boundary['answer'], 'mode': boundary['mode'],
                    'citations': [], 'retrieved': [], 'guidance': None, 'contains_sql': False,
                    'execution_kind': 'not_run', 'refusal_reason': boundary['reason'], 'refusal_detail': {},
                    'next_action': {'workspace': 'analysis', 'question': question},
                    'as_of': consultation_date(payload.as_of).isoformat(),
                    'version_context': {'used_versions': [], 'stale_refs': [], 'transition_notes': []},
                    'history_saved': False, 'thread_id': None, 'result_id': 'knowledge-' + trace_id}
                audit.record(action='knowledge.ask', user_id=identity.user_id, trace_id=trace_id,
                    outcome=boundary['mode'], safe_details={'q_len': len(question),
                        'execution_kind': 'not_run', 'decision': boundary['reason'], 'tool_steps': []})
                try:
                    from ..core.history_access import ThreadAccess
                    body['thread_id'] = request.app.state.conversation_store.append_turn(
                        identity=identity, thread_id=payload.thread_id, turn_id=trace_id, workspace='knowledge',
                        question=question, answer=body['answer'], response=body, result_id=body['result_id'],
                        access=ThreadAccess(grant_revision=identity.grant_revision, dependencies_complete=True), dependencies={})
                    body['history_saved'] = True
                except Exception:
                    import logging
                    logging.getLogger('aiyykf.history').warning('knowledge history save failed', exc_info=True)
                return JSONResponse(content=body)

            # T54 体检门禁 —— **不通过就明确拒答**，不静默降级。
            blocked = _gate(request)
            if blocked is not None:
                return _err(
                    blocked["code"],
                    blocked["message"],
                    503,
                    blocking=blocked.get("blocking", []),
                )

            from ..core.contracts import RequestContext

            ctx = RequestContext(
                identity=identity,
                release_id=None,
                trace_id=secrets.token_hex(8),
                budget=policy_budget(),
            )
            from ..core.runtime_config import resolve_embedding_settings
            from ..knowledge.embeddings import get_embedding_provider

            embedding = get_embedding_provider(
                settings=resolve_embedding_settings(
                    getattr(request.app.state, "runtime_config", None)
                )
            )            # A8: the external-request cap applies to the embedding call too.
            from ..core.policy import ExternalRequestBudget

            external_budget = ExternalRequestBudget(
                ctx.budget.max_external_requests_per_turn
            )
            if getattr(embedding, "request_budget", None) is None:
                embedding.request_budget = external_budget
            # P02：网关来自统一入口 Depends(get_model_gateway)；显式
            # use_real_model=False → 强制 offline（环境/配置里有密钥也不联网）。
            if payload.use_real_model is False:
                gateway.force_offline()
            from ..knowledge.library import consultation_date
            resolved_date = consultation_date(payload.as_of).isoformat()
            result = answer_policy_question(
                retrieval_question,
                _corpus_dir(request),
                ctx,
                as_of=resolved_date,
                event=payload.event,
                embedding_provider=embedding,
                model_gateway=gateway,
                vector_store=_vector_store(request),
            )
            # K04：知识回答模板指纹（knowledge.grounding，只落指纹不落正文）
            prompt_fp = prompt_fingerprint("knowledge.grounding")
            body: dict[str, Any] = {
                "answer": result["answer"],
                "citations": result["citations"],
                "retrieved": result["retrieved"],
                "mode": result["mode"],
                "contains_sql": False,
                # P02：执行身份随响应与运行记录给出，real/stub/test-double 不混标
                "execution_kind": gateway.execution_kind,
                # K04：模板指纹（不落正文）
                "prompt": prompt_fp,
                # T35: 版本上下文 —— 回答按哪一版制度作、哪些版本不适用、过渡安排。
                "version_context": result.get("version_context", {}),
                # T55：拒答要给**理由** —— 「压根没检索到」和「检索到了但相关性不足」
                # 用户的下一步动作完全不同（换关键词 vs 我们要改召回）。
                # **答案模块已经分好了两种，接口层之前把它丢了** ——
                # 用户只看到一句「无法回答」，两种拒答长得一模一样。
                "refusal_reason": result.get("refusal_reason"),
                "refusal_detail": result.get("refusal_detail", {}),
            }
            body["guidance"] = None
            if result["mode"] == "answered" and re.search(r"材料|步骤|流程|怎么办|如何办理|怎么申请|怎么报销", question):
                from ..knowledge.procedure import extract_procedure
                extraction_diagnostics = {"reason": "extraction_exception"}
                try:
                    guidance = extract_procedure(retrieval_question, _corpus_dir(request), ctx,
                        gateway=gateway, base_result=result, strict_grounding=True)
                    extraction_diagnostics = guidance.get("diagnostics", {"reason": guidance.get("mode", "unknown")})
                    if guidance.get("mode") == "structured" and (guidance.get("steps") or guidance.get("materials")):
                        body["guidance"] = {"steps": guidance.get("steps", []), "materials": guidance.get("materials", [])}
                except Exception:
                    # The cited answer remains usable even if optional extraction fails.
                    pass
                audit.record(action="knowledge.guidance", user_id=identity.user_id, trace_id=ctx.trace_id,
                    outcome=str(extraction_diagnostics.get("reason", "unknown")),
                    safe_details=extraction_diagnostics)
            dependencies = {d["version_id"]: d for d in result.get("dependencies") or []}
            for citation in body["citations"]:
                version_id = citation.get("version_id") or f"{citation.get('doc_id')}@{citation.get('version')}"
                citation["content_hash"] = dependencies.get(version_id, {}).get("content_hash")
            body["as_of"] = resolved_date
            audit.record(
                action="knowledge.ask",
                user_id=identity.user_id,
                trace_id=ctx.trace_id,
                outcome=result["mode"],
                safe_details={
                    "q_len": len(question),
                    "execution_kind": gateway.execution_kind,
                    "prompt": prompt_fp,
                    "decision": result.get('refusal_reason') or result['mode'],
                    "retrieved_count": len(result.get('retrieved') or []),
                    "citation_count": len(result.get('citations') or []),
                },
            )
            body["history_saved"] = False
            body["thread_id"] = None
            body["result_id"] = "knowledge-" + ctx.trace_id
            try:
                access, dependencies = knowledge_access(identity, result)
                body["thread_id"] = request.app.state.conversation_store.append_turn(
                    identity=identity, thread_id=payload.thread_id, turn_id=ctx.trace_id,
                    workspace="knowledge",
                    question=question, answer=result["answer"], response=body,
                    result_id=body["result_id"], access=access, dependencies=dependencies,
                )
                body["history_saved"] = True
            except Exception:
                import logging
                logging.getLogger("aiyykf.history").warning("knowledge history save failed", exc_info=True)
            return JSONResponse(status_code=200, content=body)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

    @router.get("/health")
    def health(request: Request) -> JSONResponse:
        """**知识库体检报告** —— 语料 / 切片 / 索引 三维。

        只报不判的指标会明确标「只报不判」；
        **测不到的显示「未测」，绝不显示 0**。
        """
        try:
            report = _health(request)
        except Exception as exc:
            return _err("HEALTH_UNAVAILABLE", f"知识库体检不可用：{exc}", 503)
        return JSONResponse(status_code=200, content=report.as_dict())

    @router.post("/procedure")
    def procedure(
        payload: KnowledgeProcedureIn,
        request: Request,
        gateway: ModelGateway = Depends(get_model_gateway),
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

            ctx = RequestContext(
                identity=identity,
                release_id=None,
                trace_id=secrets.token_hex(8),
                budget=policy_budget(),
            )
            from ..core.runtime_config import resolve_embedding_settings
            from ..knowledge.embeddings import get_embedding_provider
            from ..knowledge.procedure import extract_procedure

            embedding = get_embedding_provider(
                settings=resolve_embedding_settings(
                    getattr(request.app.state, "runtime_config", None)
                )
            )
            # P02：网关来自统一入口 Depends(get_model_gateway)；显式
            # use_real_model=False → 强制 offline（环境/配置里有密钥也不联网）。
            if payload.use_real_model is False:
                gateway.force_offline()
            result = extract_procedure(
                question,
                _corpus_dir(request),
                ctx,
                gateway=gateway,
                embedding_provider=embedding,
                vector_store=_vector_store(request),
            )
            result["contains_sql"] = False
            # P02：执行身份随响应与运行记录给出，real/stub/test-double 不混标
            result["execution_kind"] = gateway.execution_kind
            # K04：材料抽取模板指纹（knowledge.procedure_extract，不落正文）
            prompt_fp = prompt_fingerprint("knowledge.procedure_extract")
            result["prompt"] = prompt_fp
            audit.record(
                action="knowledge.procedure",
                user_id=identity.user_id,
                trace_id=ctx.trace_id,
                outcome=result["mode"],
                safe_details={
                    "q_len": len(question),
                    "execution_kind": gateway.execution_kind,
                    "prompt": prompt_fp,
                },
            )
            return JSONResponse(status_code=200, content=result)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

    # ---- M2-O02：文档生命周期运营接口（候选/验证/发布/废止；版本与指纹可查） ----

    def _pub_error(exc: Exception) -> JSONResponse:
        from ..core.identity import AccessDenied as _AD
        from ..knowledge.publication import PublicationConflict, PublicationError

        if isinstance(exc, _AD):
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        if isinstance(exc, PublicationConflict):
            return _err(exc.code, exc.message, 409)
        if isinstance(exc, PublicationError):
            return _err(exc.code, exc.message, 422)
        return _err("PUBLICATION_FAILED", str(exc), 500)

    @router.get("/documents/status")
    def document_status(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """运营视图：当前活动/候选文档的实际版本、指纹与索引指纹。"""
        try:
            _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return JSONResponse(
            status_code=200, content=_publication(request).snapshot_status()
        )

    @router.post("/documents/candidates")
    def create_document_candidate(
        payload: dict,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            candidate_id = _publication(request).create_document_candidate(
                str(payload.get("source") or ""),
                payload.get("metadata") or {},
                identity=identity,
            )
        except Exception as exc:  # noqa: BLE001 —— 统一转安全错误
            return _pub_error(exc)
        return JSONResponse(
            status_code=200,
            content={"candidate_id": candidate_id, "effective": False},
        )

    @router.post("/documents/candidates/{candidate_id}/validate")
    def validate_document_candidate(
        candidate_id: str,
        payload: dict,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            _identity(session)
            report = _publication(request).validate_candidate(
                candidate_id, reviewer=str(payload.get("reviewer") or "")
            )
        except Exception as exc:  # noqa: BLE001
            return _pub_error(exc)
        return JSONResponse(status_code=200, content=report)

    @router.post("/documents/publish")
    def publish_document_candidate(
        payload: dict,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """发布候选：活动快照 + 索引成套原子切换；失败保持旧快照。"""
        try:
            identity = _identity(session)
            base = getattr(request.app.state, "corpus_dir", None) or _default_corpus_dir()
            record = _publication(request).publish_candidate(
                str(payload.get("candidate_id") or ""),
                identity=identity,
                expected_revision=int(payload.get("expected_revision", -1)),
                base_dir=Path(base),
            )
        except Exception as exc:  # noqa: BLE001
            return _pub_error(exc)
        return JSONResponse(status_code=200, content=record)

    @router.post("/documents/retire")
    def retire_document_version(
        payload: dict,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            record = _publication(request).retire_version(
                str(payload.get("doc_id") or ""),
                str(payload.get("version") or ""),
                identity=identity,
            )
        except Exception as exc:  # noqa: BLE001
            return _pub_error(exc)
        return JSONResponse(status_code=200, content=record)

    return router
