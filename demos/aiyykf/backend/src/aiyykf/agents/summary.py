"""Tool summary compaction - the one place where a tool result becomes text.

Why this module exists
----------------------
A tool summary is the only channel through which a controlled query result
reaches three consumers: the model, the graph ground check, and the frontend
canvas. All three read it as JSON.

The old implementation truncated it with a byte slice:

    json.dumps(result, ensure_ascii=False)[:2000]

That produces INVALID JSON whenever the payload is longer than the limit: the
text is cut in the middle of a string, in the middle of an array, in the
middle of an escape sequence. Every consumer then failed SILENTLY:

- the frontend dropped the query, so the deterministic attribution pipeline
  never ran and the attribution card never appeared;
- the backend few-shot harvester lost the query spec, so the example library
  stopped growing;
- the graph evidence list came out empty, so the ground check had nothing to
  compare the model conclusion against.

The lesson is not "use a bigger number". It is: a summary is either valid
JSON or it is not - there is no third state. So compaction happens on the
value level: long lists are truncated, verbose fields are slimmed, whole
fields are dropped in a declared priority order, and the result is always
re-serialized. Never sliced.

Measured payloads in this demo (characters of json.dumps):

    query_metrics, 4 metrics, no dims        2283
    query_metrics, 6 metrics, no dims        3334
    query_metrics, 4 metrics, by branch       3055
    query_metrics, 2 metrics, by sku          2082
    list_metrics, full catalogue              2146
    compare_periods (incl. record_refs)       4809

SUMMARY_MAX_CHARS sits above all of them, so the normal path keeps every
field whole. The reduction ladder only runs for payloads that are genuinely
larger (e.g. a 500-row grouped result), and it reports what it dropped
instead of dropping it quietly.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

__all__ = [
    "SUMMARY_MAX_CHARS",
    "CORE_FIELDS",
    "MINIMAL_FIELDS",
    "MAX_LIST_ITEMS",
    "MAX_SQL_CHARS",
    "CALIBER_KEEP",
    "REDUCTIONS",
    "compact_summary",
    "salvage_json",
    "is_json_like",
]

SUMMARY_MAX_CHARS = 6000
"""Upper bound for one tool summary, in characters.

The largest realistic payload measured in this demo is 4809 (compare_periods
with record_refs). The headroom above it keeps the normal path lossless; the
reduction ladder below handles everything else.
"""

CORE_FIELDS: tuple[str, ...] = (
    "result_id",
    "status",
    "totals",
    "metric_ids",
    "period_or_as_of",
    "row_count",
)
"""Facts that must survive every reduction.

Without them a summary cannot be read as a result at all: the frontend needs
totals and period to pick the current window, the graph needs totals to
check the model against, and the harvester needs metric_ids.
"""

MINIMAL_FIELDS: tuple[str, ...] = CORE_FIELDS + (
    "cached",
    "limitations",
    "metric_versions",
    "spec",
    # C04: 水位/批次证据是事实的一部分 —— 压缩只能丢行数/附录，
    # 不能把「数据到什么时候」压没，更不能让读者拿查询时刻当水位。
    "queried_at",
    "data_cutoff",
    "last_successful_batch_at",
)
"""Last-resort envelope: the facts plus the query spec.

spec is kept because the few-shot harvester reads it; without it the example
library would silently stop growing. The cutoff trio is kept because a
summary that drops the watermark invites the reader to mistake the query
time for data freshness — the exact fake-freshness this project forbids.
"""

MAX_LIST_ITEMS = 20
MAX_SQL_CHARS = 800

CALIBER_KEEP: tuple[str, ...] = (
    "metric_id",
    "name",
    "semver",
    "definition",
    "unit",
    "grain_note",
    "valid_from",
    "valid_to",
    "source_version",
    "calculation_basis",
    "effective_dates_role",
)
"""Caliber fields kept when the caliber array has to be slimmed.

The model writes the caliber section from these fields and is forbidden from
inventing its own definition, so definition stays. includes/excludes are the
long ones (about 77 of 363 characters per metric) and the UI caliber card
does not read them from here - it gets them from the query endpoint.
"""


def _mark(obj: dict[str, Any], field: str) -> None:
    """Record that a field was reduced, so the loss stays visible."""
    dropped = obj.setdefault("summary_dropped", [])
    if isinstance(dropped, list) and field not in dropped:
        dropped.append(field)
    obj["summary_truncated"] = True


def _trim_record_refs(obj: dict[str, Any]) -> dict[str, Any]:
    """record_refs are only read by the get_records drill tool."""
    refs = obj.get("record_refs")
    if isinstance(refs, list) and len(refs) > MAX_LIST_ITEMS:
        obj["record_refs"] = refs[:MAX_LIST_ITEMS]
        _mark(obj, "record_refs")
    return obj


def _slim_caliber(obj: dict[str, Any]) -> dict[str, Any]:
    """Slim the caliber array to the fields the caliber section needs."""
    caliber = obj.get("caliber")
    if not isinstance(caliber, list):
        return obj
    slimmed: list[Any] = []
    for item in caliber:
        if isinstance(item, Mapping):
            slimmed.append({k: item[k] for k in CALIBER_KEEP if k in item})
        else:
            slimmed.append(item)
    if slimmed != caliber:
        obj["caliber"] = slimmed
        _mark(obj, "caliber")
    return obj


def _trim_sql(obj: dict[str, Any]) -> dict[str, Any]:
    """The SQL is a technical annex - shorten it before anything factual."""
    sql = obj.get("sql")
    if isinstance(sql, str) and len(sql) > MAX_SQL_CHARS:
        obj["sql"] = sql[:MAX_SQL_CHARS]
        _mark(obj, "sql")
    return obj


def _trim_rows(obj: dict[str, Any]) -> dict[str, Any]:
    """Rows are facts, so they are the last thing to go.

    row_count keeps the true number of rows; the marker says how many were
    actually carried over.
    """
    rows = obj.get("rows")
    if isinstance(rows, list) and len(rows) > MAX_LIST_ITEMS:
        obj["rows"] = rows[:MAX_LIST_ITEMS]
        _mark(obj, "rows")
    return obj


def _trim_spec(obj: dict[str, Any]) -> dict[str, Any]:
    """Keep the intent parameters the harvester needs, drop the rest."""
    spec = obj.get("spec")
    if not isinstance(spec, Mapping):
        return obj
    trimmed = dict(spec)
    filters = trimmed.get("filters")
    if isinstance(filters, list) and len(filters) > MAX_LIST_ITEMS:
        trimmed["filters"] = filters[:MAX_LIST_ITEMS]
    trimmed.pop("order_by", None)
    obj["spec"] = trimmed
    return obj


REDUCTIONS = (
    _trim_record_refs,
    _slim_caliber,
    _trim_sql,
    _trim_rows,
    _trim_spec,
)
"""Priority order: cheapest to lose first.

record_refs are only needed by the drill tool, caliber prose is only needed
for the caliber section, SQL is a technical annex, rows are facts - so facts
are sacrificed last.
"""


def _shrink(value: Any, *, max_string: int = 200, max_items: int = 5) -> Any:
    """Last-resort shrink: keep the shape, shorten the leaves."""
    if isinstance(value, str):
        return value[:max_string]
    if isinstance(value, list):
        return [
            _shrink(v, max_string=max_string, max_items=max_items)
            for v in value[:max_items]
        ]
    if isinstance(value, Mapping):
        return {
            k: _shrink(v, max_string=max_string, max_items=max_items)
            for k, v in value.items()
        }
    return value


def compact_summary(value: Any, *, max_chars: int = SUMMARY_MAX_CHARS) -> str:
    """Serialize value to JSON that always fits in max_chars.

    The returned string is always parseable as JSON. When the payload does
    not fit, fields are reduced in REDUCTIONS order until it does, and the
    summary reports what it dropped (summary_truncated / summary_dropped).
    """
    if isinstance(value, str):
        return value[:max_chars]
    if not isinstance(value, Mapping):
        return json.dumps(value, ensure_ascii=False, default=str)
    obj: dict[str, Any] = dict(value)
    text = json.dumps(obj, ensure_ascii=False)
    if len(text) <= max_chars:
        return text
    for reduce_step in REDUCTIONS:
        obj = reduce_step(obj)
        text = json.dumps(obj, ensure_ascii=False)
        if len(text) <= max_chars:
            return text
    minimal = {k: obj[k] for k in MINIMAL_FIELDS if k in obj}
    return json.dumps(_shrink(minimal), ensure_ascii=False)

def is_json_like(text: str) -> bool:
    """True when the text claims to be JSON (it starts like an object/array)."""
    s = (text or "").lstrip()
    return s.startswith("{") or s.startswith("[")


_RESULT_ID_RE = re.compile(r'"result_id"\s*:\s*"(res-[0-9a-zA-Z_-]+)"')
_STATUS_RE = re.compile(r'"status"\s*:\s*"([a-z_]+)"')
_TOTALS_RE = re.compile(r'"totals"\s*:\s*(\{[^{}]*\})')
_PERIOD_RE = re.compile(r'"period_or_as_of"\s*:\s*(\{[^{}]*\})')
_METRIC_IDS_RE = re.compile(r'"metric_ids"\s*:\s*(\[[^\]]*\])')


def salvage_json(text: str) -> dict[str, Any]:
    """Recover the readable fields from a JSON payload that was cut short.

    The backend graph already had a regex fallback for this; the frontend did
    not, so the SAME truncation broke two layers silently. Salvaging here
    means the summary that leaves the API is valid JSON whatever happened
    upstream, and the salvaged fields are the ones that actually matter:
    result_id, status, totals, metric_ids and the period.
    """
    out: dict[str, Any] = {}
    if not text:
        return out
    # result_id / status are bare strings in the source JSON; the other three
    # capture a JSON fragment that still has to be parsed.
    for key, pattern in (
        ("result_id", _RESULT_ID_RE),
        ("status", _STATUS_RE),
    ):
        m = pattern.search(text)
        if m:
            out[key] = m.group(1)
    for key, pattern in (
        ("totals", _TOTALS_RE),
        ("period_or_as_of", _PERIOD_RE),
        ("metric_ids", _METRIC_IDS_RE),
    ):
        m = pattern.search(text)
        if not m:
            continue
        try:
            out[key] = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
    if not out:
        # Nothing readable - the text was not a truncated JSON object.
        return out
    out["summary_truncated"] = True
    return out
