"""Owned conversation turns and business result snapshots in one transaction."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable

from .history_access import ThreadAccess, parse_thread_access, require_thread_access
from .identity import AccessDenied, Identity, authorize
from .state_db import initialize_state, state_connection


_PRIVATE = {"sql", "compiled_sql", "compiled_params", "tool_summaries", "access_json",
            "source_path", "api_key", "password", "system_prompt", "token", "serving_table"}


def business_snapshot(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: business_snapshot(v) for k, v in value.items() if k.lower() not in _PRIVATE}
    if isinstance(value, (list, tuple)):
        return [business_snapshot(v) for v in value]
    return value


class ConversationStore:
    def __init__(self, db_path: Path | str):
        self.path = Path(db_path)
        initialize_state(self.path)

    def header(self, thread_id: str, identity: Identity, workspace: str | None = None) -> dict:
        with state_connection(self.path) as conn:
            row = conn.execute("SELECT * FROM threads WHERE thread_id=? AND user_id=?",
                               (thread_id, identity.user_id)).fetchone()
        if row is None:
            raise KeyError(thread_id)
        if workspace and row["workspace"] != workspace:
            raise AccessDenied("WORKSPACE_MISMATCH", "会话不属于当前工作区")
        return dict(row)

    def read(self, thread_id: str, identity: Identity, *, workspace: str | None = None,
             readable_document_keys: set[str] | None = None,
             validate_dependencies: Callable[[dict], None] | None = None) -> dict:
        header = self.header(thread_id, identity, workspace)
        if header["workspace"] == "analysis":
            authorize(identity, "run_analysis")
        elif not identity.doc_scopes:
            raise AccessDenied("HISTORY_REAUTH_REQUIRED", "当前无制度阅读权限")
        with state_connection(self.path) as conn:
            rows = conn.execute("SELECT rowid,* FROM messages WHERE thread_id=? ORDER BY rowid", (thread_id,)).fetchall()
            results = {r["result_id"]: dict(r) for r in conn.execute(
                "SELECT * FROM query_results WHERE thread_id=? AND user_id=?", (thread_id, identity.user_id))}
        messages = []
        for row in rows:
            require_thread_access(parse_thread_access(row["access_json"]), identity, readable_document_keys)
            deps = json.loads(row["dependencies_json"])
            if validate_dependencies:
                validate_dependencies(deps)
            elif deps:
                raise AccessDenied("HISTORY_REAUTH_REQUIRED", "历史依赖需要重新核验")
            result = results.get(row["result_id"])
            messages.append({"message_id": row["message_id"], "role": row["role"],
                "content": row["content"], "result_id": row["result_id"], "status": row["status"],
                "created_at": row["created_at"], "legacy": bool(row["legacy"]),
                "result": json.loads(result["snapshot_json"]) if result else None})
        if not rows:
            require_thread_access(parse_thread_access(header["access_json"]), identity, readable_document_keys)
        return {"thread_id": thread_id, "workspace": header["workspace"], "title": header["title"], "messages": messages}

    def append_turn(self, *, identity: Identity, workspace: str, question: str, answer: str,
                    response: dict, access: ThreadAccess, turn_id: str,
                    thread_id: str | None = None, dataset_id: str = "", result_id: str | None = None,
                    dependencies: dict | None = None) -> str:
        if workspace not in {"analysis", "knowledge"}:
            raise ValueError("unsupported workspace")
        thread_id = thread_id or turn_id
        access_json = access.model_dump_json()
        dependencies_json = json.dumps(dependencies or {}, ensure_ascii=False)
        snapshot = json.dumps(business_snapshot({**response, "thread_id": thread_id, "history_saved": True}), ensure_ascii=False)
        with state_connection(self.path, write=True) as conn:
            row = conn.execute("SELECT user_id,workspace FROM threads WHERE thread_id=?", (thread_id,)).fetchone()
            if row is not None:
                if row["user_id"] != identity.user_id:
                    raise KeyError(thread_id)
                if row["workspace"] != workspace:
                    raise AccessDenied("WORKSPACE_MISMATCH", "会话不属于当前工作区")
                if conn.execute("SELECT 1 FROM messages WHERE thread_id=? AND turn_id=?", (thread_id, turn_id)).fetchone():
                    return thread_id
            else:
                conn.execute("""INSERT INTO threads(thread_id,user_id,workspace,title,question,answer,state,dataset_id,access_json)
                    VALUES (?,?,?,?,?,?,?,?,?)""", (thread_id, identity.user_id, workspace, question.strip()[:40],
                    question, answer, str(response.get("state") or response.get("mode") or ""), dataset_id, access_json))
            if result_id:
                conn.execute("""INSERT INTO query_results(result_id,thread_id,user_id,workspace,snapshot_json,access_json,dependencies_json)
                    VALUES (?,?,?,?,?,?,?)""", (result_id, thread_id, identity.user_id, workspace, snapshot, access_json, dependencies_json))
            for role, content in (("user", question), ("assistant", answer)):
                conn.execute("""INSERT INTO messages(message_id,thread_id,turn_id,role,content,result_id,status,access_json,dependencies_json)
                    VALUES (?,?,?,?,?,?,?,?,?)""", (uuid.uuid4().hex, thread_id, turn_id, role, content,
                    result_id if role == "assistant" else None, str(response.get("state") or response.get("mode") or ""), access_json, dependencies_json))
            conn.execute("UPDATE threads SET answer=?,state=?,access_json=?,dataset_id=?,error_code=?,retryable=? WHERE thread_id=?",
                (answer, str(response.get("state") or response.get("mode") or ""), access_json, dataset_id,
                 response.get("error_code"), int(bool(response.get("retryable"))) if response.get("error_code") else None, thread_id))
        return thread_id

    def result_thread(self, result_id: str, identity: Identity) -> str:
        with state_connection(self.path) as conn:
            row = conn.execute("SELECT thread_id FROM query_results WHERE result_id=? AND user_id=?", (result_id, identity.user_id)).fetchone()
        if row is None:
            raise KeyError(result_id)
        return row["thread_id"]
