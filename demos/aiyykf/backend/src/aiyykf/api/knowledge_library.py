"""Business read-only library; version IDs are matched, never resolved as file paths."""

from datetime import date

from fastapi import APIRouter, Cookie, Request
from fastapi.responses import JSONResponse

from ..knowledge.library import effective_documents, document_card, full_document
from ..knowledge.versions import version_identity


def build_knowledge_library_router(store):
    router = APIRouter(prefix="/api/knowledge/library", tags=["knowledge-library"])

    def error(code, message, status):
        return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)

    @router.get("")
    def library(request: Request, as_of: date | None = None, q: str = "", category: str = "",
                session: str | None = Cookie(default=None)):
        identity = store.identity_for_session(session)
        if identity is None:
            return error("UNAUTHORIZED", "请重新登录", 401)
        if not identity.doc_scopes:
            return error("ACCESS_DENIED", "当前没有制度阅读权限", 403)
        try:
            when, docs = effective_documents(request.app, identity, as_of)
        except Exception:
            return error("LIBRARY_UNAVAILABLE", "制度资料暂不可用，请稍后重试", 503)
        cards = [document_card(doc) for doc in docs]
        categories = sorted({c["category"] for c in cards})
        departments = sorted({c["owner_dept"] for c in cards if c["owner_dept"]})
        cards = [c for c in cards if (not category or c["category"] == category) and
                 (not q.strip() or q.strip().lower() in (c["title"] + " " + (c["owner_dept"] or "")).lower())]
        return {"resolved_as_of": when.isoformat(), "documents": sorted(cards, key=lambda c: (c["category"], c["title"])),
                "categories": categories, "departments": departments}

    @router.get("/{version_id}")
    def document(version_id: str, request: Request, as_of: date | None = None, content_hash: str | None = None,
                 session: str | None = Cookie(default=None)):
        identity = store.identity_for_session(session)
        if identity is None:
            return error("UNAUTHORIZED", "请重新登录", 401)
        try:
            when, docs = effective_documents(request.app, identity, as_of)
        except Exception:
            return error("LIBRARY_UNAVAILABLE", "制度资料暂不可用，请稍后重试", 503)
        doc = next((d for d in docs if version_identity(d) == version_id), None)
        if doc is None:
            return error("NOT_FOUND", "未找到可阅读的制度版本", 404)
        if content_hash and content_hash != doc.content_hash:
            return error("DOCUMENT_CHANGED", "引用原文已变化，请重新提问核对", 409)
        return {**full_document(doc), "resolved_as_of": when.isoformat()}

    return router
