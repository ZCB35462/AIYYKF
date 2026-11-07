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
        self._entries.append(
            {
                "ts": time.time(),
                "action": action,
                "user_id": user_id,
                "trace_id": trace_id,
                "outcome": outcome,
                "safe_details": details,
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
