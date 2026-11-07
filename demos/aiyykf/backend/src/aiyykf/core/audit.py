"""Sanitized audit logging (T02)."""

from __future__ import annotations

import time
from typing import Any


class AuditLog:
    """In-memory audit trail. Never stores secrets or full SQL."""

    def __init__(self) -> None:
        self._entries: list[dict[str, Any]] = []

    def record(
        self,
        *,
        action: str,
        user_id: str,
        trace_id: str,
        outcome: str,
        safe_details: dict[str, Any] | None = None,
    ) -> None:
        self._entries.append(
            {
                "ts": time.time(),
                "action": action,
                "user_id": user_id,
                "trace_id": trace_id,
                "outcome": outcome,
                "safe_details": _sanitize(safe_details or {}),
            }
        )

    def entries(self) -> list[dict[str, Any]]:
        return list(self._entries)


_FORBIDDEN_KEYS = {"password", "api_key", "secret", "token", "sql", "system_prompt"}


def _sanitize(details: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in details.items():
        if k.lower() in _FORBIDDEN_KEYS:
            continue
        if isinstance(v, str) and len(v) > 200:
            v = v[:200] + "…"
        out[k] = v
    return out
