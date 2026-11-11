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




def knowledge_index_status_payload(request: Request, runtime_config: Any) -> dict[str, Any]:
    """H5 索引一致性判定的**唯一入口**（/index-status 与 datasets/inventory 共用）。

    指纹 = compute_index_fingerprint(包标识 + doc content_hash 汇总 + chunking
    指纹 + embedding profile_id)，与 ensure_index 同一条计算路径 ——
    任何调用方不得自带指纹/语料目录口径（曾经因此出现两接口自相矛盾）。
    """
    from ..core.runtime_config import resolve_embedding_settings
    from ..knowledge.embeddings import get_embedding_provider
    from ..knowledge.pipeline import (
        _app_corpus_dir,
        build_index_material,
        compute_index_fingerprint,
        index_status,
    )

    from .knowledge import _vector_store as resolve_store

    material = build_index_material(_app_corpus_dir(request.app), runtime=runtime_config)
    provider = get_embedding_provider(settings=resolve_embedding_settings(runtime_config))
    fingerprint = compute_index_fingerprint(
        pack_id=material["pack_id"],
        docs=material["docs"],
        chunking_fp=material["chunking_fp"],
        embedding_profile=str(getattr(provider, "profile_id", "") or ""),
    )
    return index_status(
        chunks=material["chunks"],
        vector_store=resolve_store(request),
        runtime=runtime_config,
        fingerprint=fingerprint,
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

    def _authorized_read(session: str | None, x_csrf_token: str | None):
        """只读鉴权（documents 目录）：view_documents 或 publish_config 任一即可。

        写操作类接口（reindex 等）维持 publish_config 不变；两者都没有时
        403 FORBIDDEN 且 message 明确告知所需能力。
        """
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
        caps = frozenset(getattr(identity, "capabilities", ()) or ())
        if "view_documents" not in caps and "publish_config" not in caps:
            raise AccessDenied(
                "FORBIDDEN", "需要「查看文档」或「发布配置」能力才能查看文档目录"
            )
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
        # 同源判定：唯一入口 knowledge_index_status_payload（inventory 共用）
        return JSONResponse(
            status_code=200, content=knowledge_index_status_payload(request, runtime_config)
        )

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


    @router.get("/documents")
    def list_documents(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """L1：当前活动语料包的文档台账（只读、不含正文）。

        字段来源：frontmatter（doc_id/title/version/status/effective_range/
        read_scopes/category）+ 包 manifest（doc_type）+ 正文首行「责任部门：」
        （owner_dept，无则 null）。语料包缺失 → state=missing + 空列表，不编造。

        鉴权（只读）：view_documents 或 publish_config 任一即可（L5-2：评审角色
        看文档目录属合理只读需求）；写接口维持 publish_config。
        """
        try:
            _authorized_read(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        import os
        import re as _re
        from pathlib import Path

        from ..knowledge.corpus import load_corpus
        from ..knowledge.pipeline import _app_corpus_dir

        root = Path(_app_corpus_dir(request.app))
        pack = os.environ.get("AIYYKF_CORPUS_PACK") or root.name
        if not root.is_dir():
            return JSONResponse(
                status_code=200,
                content={"pack": pack, "state": "missing", "doc_count": 0, "categories": []},
            )

        # 包 manifest（doc_type 等补充字段；reviewed-corpus 无 manifest → null）
        manifest_by_id: dict[str, dict] = {}
        manifest_path = root.parent / "manifest.json"
        if manifest_path.is_file():
            try:
                import json as _json

                raw = _json.loads(manifest_path.read_text(encoding="utf-8"))
                for entry in raw.get("docs") or []:
                    if isinstance(entry, dict) and entry.get("doc_id"):
                        manifest_by_id[str(entry["doc_id"])] = entry
            except (OSError, ValueError):
                manifest_by_id = {}

        owner_re = _re.compile(r"责任部门[：:]\s*([^\s（(，。；\n]+)")
        docs: list[dict] = []
        try:
            corpus = load_corpus(root)
        except Exception:  # noqa: BLE001 — 语料损坏如实报 missing，不编造
            return JSONResponse(
                status_code=200,
                content={"pack": pack, "state": "missing", "doc_count": 0, "categories": []},
            )
        for doc in corpus:
            body = str(getattr(doc, "body", "") or "")
            owner_match = owner_re.search(body)
            entry = manifest_by_id.get(str(getattr(doc, "doc_id", "")), {})
            docs.append(
                {
                    "doc_id": getattr(doc, "doc_id", ""),
                    "title": getattr(doc, "title", ""),
                    "version": getattr(doc, "version", ""),
                    "status": entry.get("status") or getattr(doc, "status", ""),
                    "owner_dept": owner_match.group(1) if owner_match else None,
                    "effective_range": getattr(doc, "effective_range", ""),
                    "doc_type": entry.get("doc_type"),
                    "read_scopes": sorted(getattr(doc, "read_scopes", ()) or ()),
                    "category": getattr(doc, "category", ""),
                }
            )
        docs.sort(key=lambda d: str(d["doc_id"]))

        by_category: dict[str, list[dict]] = {}
        for doc in docs:
            by_category.setdefault(str(doc.get("category") or "未分类"), []).append(doc)
        categories = [
            {
                "category": name,
                "count": len(items),
                "docs": [{k: v for k, v in d.items() if k != "category"} for d in items],
            }
            for name, items in sorted(by_category.items())
        ]
        return JSONResponse(
            status_code=200,
            content={
                "pack": pack,
                "state": "ok",
                "doc_count": len(docs),
                "categories": categories,
            },
        )

    return router
