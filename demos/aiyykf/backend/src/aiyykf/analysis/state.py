"""AnalysisState for the result-feedback analysis graph (T07).

Contract fields (T07 brief): clarified metric/period/scope, condition_revision,
result_refs. Cache keys bind spec/scope/catalog/dataset/tool versions.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

# Bumped when the query_metrics tool surface changes — part of the cache key.
QUERY_METRICS_TOOL_VERSION = "query_metrics/1"
LIST_METRICS_TOOL_VERSION = "list_metrics/1"


@dataclass
class AnalysisState:
    """Per-run analysis state. LangGraph-friendly (plain dataclass)."""

    # user question / model conversation
    question: str
    history: list[dict[str, str]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)

    # clarified analysis conditions (already resolved against user > defaults)
    metric_ids: list[str] = field(default_factory=list)
    period: dict[str, Any] | None = None
    as_of: str | None = None
    scope: list[str] = field(default_factory=list)

    # bump when user conditions change; stale cached results must not be reused
    condition_revision: int = 1

    # AnalysisResult.result_id values produced during this run
    result_refs: list[str] = field(default_factory=list)

    # compact per-query facts: {"totals":..., "period_or_as_of":..., "status":...}
    evidence: list[dict[str, Any]] = field(default_factory=list)

    # tool observations (status/summary only — no hidden reasoning)
    observations: list[dict[str, Any]] = field(default_factory=list)

    # loop control
    status: str = "running"  # running|completed|needs_clarification|denied|budget_exceeded|failed
    content: str | None = None
    error: str | None = None
    # P7-E fail-loud 归因（可空、向后兼容）：稳定错误码 + 是否可重试
    error_code: str | None = None
    retryable: bool = False
    model_requests: int = 0
    step: int = 0
    ground_retries: int = 0

    # A8: the caps that are counted *inside* the run, not on the context.
    #
    # The model-request and tool-call caps live on RequestContext.budget
    # (they are per-turn limits the caller sets). These three are properties
    # of the run itself, so they are counted here:
    #
    #   turn_started_at  - wall clock anchor for max_turn_duration_seconds
    #   external_calls   - outbound requests (embeddings / rerank / HTTP)
    #   evidence_tokens  - approximate token size of the evidence handed back
    #
    # A cap that lives only in a YAML file is a promise; a cap that is
    # counted is a control.
    turn_started_at: float | None = None
    external_calls: int = 0
    evidence_tokens: int = 0

    # RequestContext is bound per run and is NOT a serializable contract field
    ctx: Any = None


def cache_key(
    *,
    spec: dict[str, Any],
    scope: list[str] | tuple[str, ...],
    catalog_version: str,
    dataset_id: str,
    tool_version: str = QUERY_METRICS_TOOL_VERSION,
    metric_versions: list[str] | tuple[str, ...] | dict[str, str] | None = None,
) -> str:
    """Cache key binds spec/scope/catalog/dataset/tool version.

    Reading a cached result still re-authorizes — see tools.query_metrics_tool.

    T32: the key also binds ``metric_versions`` — the caliber versions that
    were actually in effect for this query. Without it, a per-metric caliber
    change (which does **not** bump the global ``catalog_version``) would still
    hit the old cached number — a real stale-data bug, not a theoretical one.
    """
    if isinstance(metric_versions, dict):
        versions = sorted(f"{k}@{v}" for k, v in metric_versions.items())
    elif metric_versions is None:
        versions = []
    else:
        versions = sorted(str(v) for v in metric_versions)
    payload = {
        "spec": spec,
        "scope": sorted(scope),
        "catalog_version": catalog_version,
        "dataset_id": dataset_id,
        "tool_version": tool_version,
        "metric_versions": versions,
    }
    blob = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def resolve_conditions(
    user: dict[str, Any],
    defaults: dict[str, Any],
) -> dict[str, Any]:
    """User conditions take priority over personal defaults.

    A key present in ``user`` with a non-None value overrides the default.
    Missing or None user values fall back to the default.
    """
    merged = dict(defaults)
    for key, value in user.items():
        if value is not None:
            merged[key] = value
    return merged


def bump_condition_revision(state: AnalysisState, **conditions: Any) -> int:
    """Return the new condition_revision, bumping it when clarified conditions change."""
    changed = False
    for key, value in conditions.items():
        if value is None:
            continue
        current = getattr(state, key, None)
        if current != value:
            changed = True
    if changed:
        state.condition_revision += 1
    return state.condition_revision
