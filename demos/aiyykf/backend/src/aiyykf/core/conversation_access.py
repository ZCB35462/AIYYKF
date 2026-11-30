"""Recheck current data and document dependencies before exposing saved turns."""

from __future__ import annotations

from types import SimpleNamespace
import hashlib

from .identity import AccessDenied


def readable_documents(app, identity) -> dict[str, str]:
    from ..knowledge.corpus import allowed_documents, load_corpus
    from ..knowledge.pipeline import _app_corpus_dir
    from ..knowledge.versions import version_identity
    docs = allowed_documents(SimpleNamespace(identity=identity), load_corpus(_app_corpus_dir(app)))
    return {version_identity(d): d.content_hash for d in docs if d.status not in {"retired", "withdrawn", "draft", "candidate", "废止", "已废止", "草稿"}}


def catalog_fingerprint() -> str:
    from .assets import catalog_path
    return hashlib.sha256(catalog_path().read_bytes()).hexdigest()


def read_conversation(app, identity, thread_id, *, workspace=None):
    from ..analysis.capabilities import dataset_fingerprint
    from .conversations import ConversationStore

    service: ConversationStore = app.state.conversation_store
    header = service.header(thread_id, identity, workspace)
    try:
        documents = readable_documents(app, identity) if header["workspace"] == "knowledge" else {}
    except Exception as exc:
        raise AccessDenied("HISTORY_REAUTH_REQUIRED", "无法核验历史资料依赖") from exc

    def validate(dependencies):
        if dependencies.get("dataset_fingerprint"):
            path = getattr(app.state, "business_db_path", None)
            if path is None or dependencies.get("dataset_id") != getattr(app.state, "dataset_id", None) or dataset_fingerprint(path) != dependencies["dataset_fingerprint"]:
                raise AccessDenied("HISTORY_REAUTH_REQUIRED", "历史数据版本已变化，请重新提问")
        if dependencies.get("catalog_fingerprint") and catalog_fingerprint() != dependencies["catalog_fingerprint"]:
            raise AccessDenied("HISTORY_REAUTH_REQUIRED", "指标定义已变化，请重新提问")
        for item in dependencies.get("documents", []):
            if documents.get(item["version_id"]) != item["content_hash"]:
                raise AccessDenied("HISTORY_REAUTH_REQUIRED", "历史制度已变化或不再可读，请重新提问")

    return service.read(thread_id, identity, workspace=workspace, readable_document_keys=set(documents), validate_dependencies=validate)


def analysis_dependencies(app, *, database_path=None, dataset_id=None) -> dict:
    from ..analysis.capabilities import dataset_fingerprint
    return {"dataset_id": str(app.state.dataset_id if dataset_id is None else dataset_id),
            "dataset_fingerprint": dataset_fingerprint(app.state.business_db_path if database_path is None else database_path),
            "catalog_fingerprint": catalog_fingerprint()}


def knowledge_access(identity, result):
    from .history_access import ThreadAccess
    deps = list(result.get("dependencies") or [])
    citations = result.get("citations") or []
    dependency_ids = {d.get("version_id") for d in deps if d.get("content_hash")}
    citation_ids = {c.get("version_id") or (str(c.get("doc_id")) + "@" + str(c.get("version"))) for c in citations}
    complete = bool(identity.doc_scopes) and citation_ids <= dependency_ids
    access = ThreadAccess(grant_revision=identity.grant_revision,
        document_keys=[d["version_id"] for d in deps], dependencies_complete=complete)
    return access, {"documents": deps}


def history_messages(conversation):
    return [{"role": m["role"], "content": m["content"]} for m in conversation["messages"][-6:]]
