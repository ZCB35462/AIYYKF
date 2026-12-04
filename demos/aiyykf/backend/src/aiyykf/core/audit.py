"""Sanitized audit logging (T02)."""

from __future__ import annotations

import json
import logging
import time
from typing import Any
from pathlib import Path

#: 错误响应体的结构化日志（WARNING → stderr → 容器日志）。
#: ask/查询类失败的 body（code/message/safe_details）只回客户端时，
#: 服务端只剩访问行状态码、事后无从诊断 —— 这里补上落盘。
_error_logger = logging.getLogger("aiyykf.api.error")


def log_error_response(body: dict[str, Any]) -> None:
    """把错误响应体落一条日志行（body= 后为 JSON，便于 grep/jq）。"""
    _error_logger.warning(
        "error_response body=%s",
        json.dumps(body, ensure_ascii=False, default=str),
    )


class AuditLog:
    """In-memory audit trail. Never stores secrets or full SQL."""

    def __init__(self, *, db_path: Path | str | None = None) -> None:
        self._entries: list[dict[str, Any]] = []
        self._db_path = Path(db_path) if db_path is not None else None
        if self._db_path is not None:
            from .state_db import initialize_state
            initialize_state(self._db_path)

    def record(
        self,
        *,
        action: str,
        user_id: str,
        trace_id: str,
        outcome: str,
        safe_details: dict[str, Any] | None = None,
        latency_ms: float | None = None,
        usage: dict[str, int] | None = None,
    ) -> None:
        """Append one audit entry.

        T31: optional latency_ms / usage let an audit row carry the measured
        cost of the action it describes. They are recorded as numbers only —
        no prompts, no SQL, no token values.
        """
        details = _sanitize(safe_details or {})
        if latency_ms is not None:
            details["latency_ms"] = round(float(latency_ms), 3)
        if usage:
            safe_usage = {
                k: int(v)
                for k, v in usage.items()
                if isinstance(v, (int, float)) and v >= 0
            }
            if safe_usage:
                details["usage"] = safe_usage
        entry = {
                "ts": time.time(),
                "action": action,
                "user_id": user_id,
                "trace_id": trace_id,
                "outcome": outcome,
                "safe_details": details,
            }
        if self._db_path is None:
            self._entries.append(entry)
        else:
            from .state_db import state_connection
            with state_connection(self._db_path, write=True) as conn:
                conn.execute("INSERT INTO audit_events(ts,action,user_id,trace_id,outcome,safe_details_json) VALUES (?,?,?,?,?,?)",
                    (entry["ts"], action, user_id, trace_id, outcome, json.dumps(details, ensure_ascii=False)))

    def entries(self) -> list[dict[str, Any]]:
        if self._db_path is not None:
            from .state_db import state_connection
            with state_connection(self._db_path) as conn:
                return [{"ts": r["ts"], "action": r["action"], "user_id": r["user_id"],
                         "trace_id": r["trace_id"], "outcome": r["outcome"],
                         "safe_details": json.loads(r["safe_details_json"])} for r in conn.execute("SELECT * FROM audit_events ORDER BY id")]
        return list(self._entries)


_FORBIDDEN_KEYS = {"password", "api_key", "secret", "token", "sql", "system_prompt"}


def _sanitize(details: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in details.items():
        if k.lower() in _FORBIDDEN_KEYS:
            continue
        out[k] = _sanitize_value(v)
    return out


def _sanitize_value(value):
    if isinstance(value, dict):
        return _sanitize(value)
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, str):
        return value[:200] + "…" if len(value) > 200 else value
    return value
