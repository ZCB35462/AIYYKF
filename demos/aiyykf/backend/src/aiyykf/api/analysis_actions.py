"""Personal saved query definitions and authorized result exports."""

from __future__ import annotations

import csv
import io
import json
import secrets
from decimal import Decimal

from fastapi import APIRouter, Cookie, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from ..core.conversation_access import read_conversation
from ..core.identity import AccessDenied
from ..core.state_db import state_connection


class ResultAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result_id: str


def authorized_snapshot(request, identity, result_id):
    service = request.app.state.conversation_store
    thread_id = service.result_thread(result_id, identity)
    conversation = read_conversation(request.app, identity, thread_id, workspace="analysis")
    return next(m["result"] for m in conversation["messages"] if m["result_id"] == result_id)


def build_analysis_actions_router(store):
    router = APIRouter(prefix="/api/analysis", tags=["analysis-actions"])
    with state_connection(store._db_path, write=True) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
        if "is_favorite" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0")
        if "saved_query_json" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN saved_query_json TEXT")

    def identity_for(session, csrf=None, write=False):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "请重新登录")
        if "run_analysis" not in identity.capabilities or not identity.data_scopes:
            raise AccessDenied("ACCESS_DENIED", "无权访问经营数据")
        if write:
            sess = store.get_session(session)
            if not sess or not csrf or not secrets.compare_digest(sess.csrf_token, csrf):
                raise AccessDenied("CSRF_FAILED", "请求校验失败")
        return identity

    def error(exc):
        if isinstance(exc, (KeyError, StopIteration)):
            return JSONResponse({"error": {"code": "NOT_FOUND", "message": "记录不存在"}}, status_code=404)
        return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=401 if exc.code == "UNAUTHORIZED" else 409 if exc.code == "HISTORY_REAUTH_REQUIRED" else 403)

    @router.get("/favorites")
    def favorites(request: Request, session: str | None = Cookie(default=None)):
        try:
            identity = identity_for(session)
            with state_connection(store._db_path) as conn:
                rows = conn.execute("SELECT m.result_id,m.saved_query_json,m.access_json,t.title FROM messages m JOIN threads t ON m.thread_id=t.thread_id WHERE t.user_id=? AND m.is_favorite=1 ORDER BY m.rowid DESC LIMIT 20", (identity.user_id,)).fetchall()
            output = []
            for row in rows:
                try:
                    from ..core.history_access import parse_thread_access, require_thread_access
                    require_thread_access(parse_thread_access(row["access_json"]), identity)
                except (AccessDenied, KeyError):
                    continue
                output.append({"id": row["result_id"], "title": row["title"], "query_spec": json.loads(row["saved_query_json"])})
            return {"favorites": output}
        except AccessDenied as exc:
            return error(exc)

    @router.post("/favorites")
    def favorite(payload: ResultAction, request: Request, session: str | None = Cookie(default=None), x_csrf_token: str | None = Header(default=None)):
        try:
            identity = identity_for(session, x_csrf_token, True)
            snapshot = authorized_snapshot(request, identity, payload.result_id)
            spec = snapshot.get("query_spec")
            if not spec:
                return JSONResponse({"error": {"code": "NO_QUERY", "message": "此回答没有可保存的查询"}}, status_code=400)
            with state_connection(store._db_path, write=True) as conn:
                conn.execute("UPDATE messages SET is_favorite=1,saved_query_json=? WHERE result_id=? AND role='assistant'",
                             (json.dumps(spec), payload.result_id))
            return {"saved": True}
        except (AccessDenied, KeyError, StopIteration) as exc:
            return error(exc)

    @router.delete("/favorites/{result_id}")
    def remove(result_id: str, request: Request, session: str | None = Cookie(default=None), x_csrf_token: str | None = Header(default=None)):
        try:
            identity = identity_for(session, x_csrf_token, True)
            with state_connection(store._db_path, write=True) as conn:
                conn.execute("UPDATE messages SET is_favorite=0,saved_query_json=NULL WHERE result_id=? AND thread_id IN (SELECT thread_id FROM threads WHERE user_id=?)", (result_id, identity.user_id))
            return {"removed": True}
        except AccessDenied as exc:
            return error(exc)

    @router.post("/export")
    def export(payload: ResultAction, request: Request, session: str | None = Cookie(default=None), x_csrf_token: str | None = Header(default=None)):
        try:
            identity = identity_for(session, x_csrf_token, True)
            if "export_analysis" not in identity.capabilities:
                raise AccessDenied("ACCESS_DENIED", "当前账号没有数据导出权限")
            snapshot = authorized_snapshot(request, identity, payload.result_id)
            facts = snapshot.get("facts") or {}
            rows = facts.get("rows") or [facts.get("totals") or {}]
            from ..analysis.catalog import load_catalog
            from ..core.assets import catalog_path
            catalog = load_catalog(catalog_path())
            stream = io.StringIO()
            columns = list(dict.fromkeys(k for row in rows for k in row))
            labels = {"channel": "渠道", "region": "地区", "branch": "分公司", "event_count": "事件数"}
            def label(column):
                if column in catalog.metrics:
                    m = catalog.get(column)
                    return m.name + ("（元）" if m.unit == "cent" else "（"+m.unit+"）")
                return labels.get(column, column)
            def safe(value):
                return "'"+value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
            writer = csv.writer(stream)
            writer.writerow([safe(label(c)) for c in columns])
            def value(row, key):
                raw = row.get(key)
                if key in catalog.metrics and catalog.get(key).unit == "cent" and isinstance(raw, (int, float)):
                    return f"{Decimal(str(raw))/Decimal(100):.2f}"
                return safe(raw)
            writer.writerows([value(row, k) for k in columns] for row in rows)
            request.app.state.audit.record(action="analysis.export", user_id=identity.user_id,
                trace_id=secrets.token_hex(8), outcome="success", safe_details={"result_id": payload.result_id, "rows": len(rows)})
            return Response("\ufeff" + stream.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="analysis.csv"'})
        except (AccessDenied, KeyError, StopIteration) as exc:
            return error(exc)

    return router
