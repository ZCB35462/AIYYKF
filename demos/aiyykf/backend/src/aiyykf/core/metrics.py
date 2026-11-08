"""Latency / usage instrumentation (T31).

One turn of work produces a `TurnMetrics` record: wall-clock latency split by
stage plus token usage. Stages are measured, never estimated:

    total       — end-to-end, from request entry to response ready
    model      — text-model round trips (sum of gateway call durations)
    model_ttfb — time to first token of the *first* model call
    sql_compile— QuerySpec validation + SQL compilation
    sql_exec   — guard + EXPLAIN dry-plan + actual SELECT execution
    tool_total — sum of all tool invocations (includes sql_compile/sql_exec)

Everything is in milliseconds (float). The record is **never** part of the
business projection — it is technical metadata and stays server-side.

Design constraints:
- No new dependency. Pure stdlib.
- Fail-open: instrumentation must never break a query. Every write is
  best-effort and guarded.
- The sink is pluggable so tests can capture without touching disk.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class TurnMetrics:
    """Per-turn latency + usage record. All durations in milliseconds."""

    trace_id: str = ""
    stages_ms: dict[str, float] = field(default_factory=dict)
    usage: dict[str, int] = field(default_factory=dict)
    model_calls: int = 0
    tool_calls: int = 0
    sql_compilations: int = 0
    sql_executions: int = 0
    # A8: outbound requests (embeddings / rerank / vector store). The
    # policy caps them per turn, so they have to be counted.
    external_calls: int = 0
    started_at: float = 0.0

    def add_stage(self, name: str, milliseconds: float) -> None:
        """Accumulate into a stage. Repeated stages sum (e.g. N model calls)."""
        if milliseconds < 0:
            return
        self.stages_ms[name] = self.stages_ms.get(name, 0.0) + milliseconds

    def set_stage(self, name: str, milliseconds: float) -> None:
        """Overwrite a stage (used for first-token latency, which is not additive)."""
        if milliseconds < 0:
            return
        self.stages_ms[name] = milliseconds

    def merge_usage(self, usage: dict[str, int] | None) -> None:
        """Sum token counters. Unknown keys are kept as-is; negatives ignored."""
        if not usage:
            return
        for key, value in usage.items():
            try:
                amount = int(value)
            except (TypeError, ValueError):
                continue
            if amount < 0:
                continue
            self.usage[key] = self.usage.get(key, 0) + amount

    @property
    def total_ms(self) -> float:
        return self.stages_ms.get("total", 0.0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "stages_ms": {k: round(v, 3) for k, v in self.stages_ms.items()},
            "usage": dict(self.usage),
            "model_calls": self.model_calls,
            "tool_calls": self.tool_calls,
            "sql_compilations": self.sql_compilations,
            "sql_executions": self.sql_executions,
            "external_calls": self.external_calls,
        }


class MetricsCollector:
    """Holds one `TurnMetrics` per trace_id.

    The collector is shared by the API layer (which creates it per request) and
    passed down to the gateway / tools, which only ever call `record_*`.
    """

    def __init__(self, trace_id: str = "") -> None:
        self._lock = threading.Lock()
        self._records: dict[str, TurnMetrics] = {}
        # The collector's own trace id. `snapshot()` with no argument resolves
        # to this key, so the recorder and the reader must agree on it —
        # otherwise a caller records under "t-1" and reads back "default".
        self._trace_id = trace_id

    @property
    def trace_id(self) -> str:
        return self._trace_id

    def for_trace(self, trace_id: str | None = None) -> TurnMetrics:
        """Get (or create) the record for a trace."""
        key = trace_id or self._trace_id or "default"
        with self._lock:
            rec = self._records.get(key)
            if rec is None:
                rec = TurnMetrics(trace_id=key, started_at=time.time())
                self._records[key] = rec
            return rec

    def record_model_call(
        self,
        *,
        duration_ms: float,
        usage: dict[str, int] | None = None,
        ttfb_ms: float | None = None,
        trace_id: str | None = None,
    ) -> None:
        rec = self.for_trace(trace_id)
        with self._lock:
            rec.add_stage("model", duration_ms)
            rec.model_calls += 1
            rec.merge_usage(usage)
            if ttfb_ms is not None and "model_ttfb" not in rec.stages_ms:
                rec.set_stage("model_ttfb", ttfb_ms)

    def record_tool_call(
        self,
        *,
        duration_ms: float,
        trace_id: str | None = None,
    ) -> None:
        rec = self.for_trace(trace_id)
        with self._lock:
            rec.add_stage("tool_total", duration_ms)
            rec.tool_calls += 1

    def record_sql_compile(
        self, *, duration_ms: float, trace_id: str | None = None
    ) -> None:
        rec = self.for_trace(trace_id)
        with self._lock:
            rec.add_stage("sql_compile", duration_ms)
            rec.sql_compilations += 1

    def record_sql_exec(
        self, *, duration_ms: float, trace_id: str | None = None
    ) -> None:
        rec = self.for_trace(trace_id)
        with self._lock:
            rec.add_stage("sql_exec", duration_ms)
            rec.sql_executions += 1

    def record_external_call(self, trace_id: str | None = None) -> None:
        """Count one outbound request (A8: the external-request cap)."""
        rec = self.for_trace(trace_id)
        with self._lock:
            rec.external_calls += 1

    def record_total(self, duration_ms: float, trace_id: str | None = None) -> None:
        rec = self.for_trace(trace_id)
        with self._lock:
            rec.set_stage("total", duration_ms)

    def snapshot(self, trace_id: str | None = None) -> TurnMetrics:
        if trace_id is None and not self._trace_id:
            # No default trace configured and no explicit trace asked for:
            # if exactly one record exists, that IS the turn being read.
            with self._lock:
                if len(self._records) == 1:
                    return next(iter(self._records.values()))
        return self.for_trace(trace_id)

    def as_dict(self, trace_id: str | None = None) -> dict[str, Any]:
        return self.snapshot(trace_id).as_dict()


# --- file sink ----------------------------------------------------------------

class JsonlMetricsSink:
    """Append turn metrics as JSON lines to a file.

    Used by the performance-baseline harness. Failures are swallowed: writing
    evidence must never take the product down.
    """

    def __init__(self, path: Any) -> None:
        self._path = path
        self._lock = threading.Lock()

    def write(self, payload: dict[str, Any]) -> None:
        import json

        try:
            from pathlib import Path

            p = Path(self._path)
            p.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                with p.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception:  # noqa: BLE001 — instrumentation is best-effort
            pass


class MetricsSink:
    """Fan-out sink. Keeps a bounded in-memory ring plus optional callbacks."""

    def __init__(self, max_records: int = 1000) -> None:
        self._lock = threading.Lock()
        self._records: list[dict[str, Any]] = []
        self._max = max_records
        self._callbacks: list[Callable[[dict[str, Any]], None]] = []

    def add_callback(self, fn: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            self._callbacks.append(fn)

    def write(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self._records.append(payload)
            if len(self._records) > self._max:
                del self._records[: len(self._records) - self._max]
            callbacks = list(self._callbacks)
        for fn in callbacks:
            try:
                fn(payload)
            except Exception:  # noqa: BLE001 — a bad callback must not break a turn
                pass

    def records(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._records)


__all__ = [
    "JsonlMetricsSink",
    "MetricsCollector",
    "MetricsSink",
    "TurnMetrics",
]
