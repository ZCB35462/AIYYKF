"""Tool summaries must always be valid JSON.

The accident this file is about
-------------------------------
A tool summary is the only channel through which a controlled query result
reaches the model, the graph ground check and the frontend canvas. All three
read it as JSON.

The old implementation truncated it with a byte slice:

    json.dumps(result, ensure_ascii=False)[:2000]

For a payload longer than the limit that cut the text in the middle of a
string. Every consumer then failed SILENTLY, and the failures looked like
unrelated product bugs:

- the frontend dropped the query, so the deterministic attribution pipeline
  never ran and the attribution card never appeared;
- the few-shot harvester lost the query spec, so the example library stopped
  growing;
- the graph evidence list came out empty, so the ground check had nothing to
  compare the model conclusion against.

Measured on the live demo (2026-11-08, human-journey-demo):

    len(summary) = 2000
    json.loads   -> JSONDecodeError: Unterminated string starting at
                    line 1 column 1995

The rule this file enforces: a summary is either valid JSON or it is not -
there is no third state. Compaction happens on the value level, never by
slicing text.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiyykf.agents.registry import ToolRegistry, _as_summary
from aiyykf.agents.summary import (
    SUMMARY_MAX_CHARS,
    compact_summary,
    is_json_like,
    salvage_json,
)
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget


def make_ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-summary",
        budget=Budget(),
    )


def query_payload(
    *,
    metrics: int = 4,
    rows: int = 0,
    caliber_items: int = 4,
    sql_len: int = 260,
) -> dict:
    """A payload shaped like the real query_metrics projection."""
    return {
        "result_id": "res-abc123",
        "status": "completed",
        "totals": {f"M{i:02d}": 1000000 * i for i in range(1, metrics + 1)},
        "metric_ids": [f"M{i:02d}" for i in range(1, metrics + 1)],
        "period_or_as_of": {
            "start": "2026-02-01",
            "end": "2026-03-01",
            "tz": "Asia/Shanghai",
        },
        "row_count": rows,
        "rows": [
            {"sku": f"商品{i}", "M01": 100000, "M04": 12} for i in range(rows)
        ],
        "limitations": [],
        "cached": False,
        "metric_versions": {"M01": "1.0.0"},
        "caliber": [
            {
                "metric_id": f"M{i:02d}",
                "name": f"指标{i}",
                "semver": "1.0.0",
                "definition": "支付事件成功金额合计，按支付发生期归属",
                "includes": ["全渠道成功支付事件", "含第三方支付渠道"],
                "excludes": ["未支付订单", "支付失败订单", "测试订单"],
                "unit": "cent",
                "grain_note": "transaction，按支付发生期归属",
                "valid_from": "1970-01-01",
                "valid_to": None,
                "change_reason": "",
                "approved_by": "",
                "source_version": "v1",
            }
            for i in range(1, caliber_items + 1)
        ],
        "sql": "SELECT metric_id, SUM(metric_value) FROM ads_cash_metric " + "x" * sql_len,
        "spec": {
            "metric_ids": [f"M{i:02d}" for i in range(1, metrics + 1)],
            "period": {"start": "2026-02-01", "end": "2026-03-01"},
            "group_by": [],
            "filters": [],
            "limit": 20,
        },
    }


# ---------------------------------------------------------------------------
# the core rule
# ---------------------------------------------------------------------------

def test_a_typical_query_summary_is_valid_json() -> None:
    summary = _as_summary(query_payload())
    parsed = json.loads(summary)
    assert parsed["status"] == "completed"
    assert parsed["totals"]["M01"] == 1000000
    assert parsed["period_or_as_of"]["start"] == "2026-02-01"


def test_a_large_query_summary_is_still_valid_json() -> None:
    """The payload that used to break: 300 grouped rows + 6 metrics."""
    payload = query_payload(metrics=6, rows=300, caliber_items=6, sql_len=900)
    summary = _as_summary(payload)
    parsed = json.loads(summary)  # must not raise
    assert parsed["status"] == "completed"
    # the facts survive
    assert parsed["totals"]["M03"] == 3000000
    assert parsed["metric_ids"] == ["M01", "M02", "M03", "M04", "M05", "M06"]
    assert parsed["period_or_as_of"]["end"] == "2026-03-01"


def test_the_summary_is_never_longer_than_the_budget() -> None:
    payload = query_payload(metrics=8, rows=500, caliber_items=8, sql_len=4000)
    summary = _as_summary(payload)
    assert len(summary) <= SUMMARY_MAX_CHARS
    json.loads(summary)


def test_the_summary_reports_what_it_dropped() -> None:
    """A silent reduction is how the original bug hid for so long."""
    payload = query_payload(metrics=6, rows=300, caliber_items=6, sql_len=900)
    parsed = json.loads(_as_summary(payload))
    assert parsed.get("summary_truncated") is True
    assert parsed.get("summary_dropped")


def test_row_count_keeps_the_true_row_count() -> None:
    """Truncating the rows must not make row_count lie."""
    payload = query_payload(rows=300)
    parsed = json.loads(_as_summary(payload))
    assert parsed["row_count"] == 300
    assert len(parsed["rows"]) < 300


# ---------------------------------------------------------------------------
# the reduction ladder keeps the facts and drops the annexes first
# ---------------------------------------------------------------------------

def test_the_reduction_ladder_drops_the_annexes_before_the_facts() -> None:
    payload = query_payload(metrics=4, rows=200, caliber_items=4, sql_len=4000)
    parsed = json.loads(_as_summary(payload))
    dropped = parsed.get("summary_dropped") or []
    assert "sql" in dropped
    # the facts are still there
    assert parsed["totals"]
    assert parsed["period_or_as_of"]["start"] == "2026-02-01"


def test_the_query_spec_survives_because_the_harvester_needs_it() -> None:
    payload = query_payload(metrics=4, rows=200, caliber_items=4, sql_len=4000)
    parsed = json.loads(_as_summary(payload))
    assert parsed["spec"]["metric_ids"]
    assert parsed["spec"]["period"]["start"] == "2026-02-01"


def test_the_caliber_section_fields_survive_the_slimming() -> None:
    """The model writes the caliber section from these fields and is
    forbidden from inventing its own definition."""
    payload = query_payload(metrics=6, rows=300, caliber_items=6, sql_len=900)
    parsed = json.loads(_as_summary(payload))
    caliber = parsed.get("caliber") or []
    assert caliber
    for item in caliber:
        assert item["metric_id"]
        assert item["semver"]
        assert "definition" in item
        assert item["source_version"]


# ---------------------------------------------------------------------------
# the salvage path: a summary that arrives cut short from somewhere else
# ---------------------------------------------------------------------------

def test_a_cut_short_summary_can_be_salvaged() -> None:
    """This is the failure the frontend hit: valid prefix, invalid JSON."""
    cut = (
        '{"result_id": "res-abc123", "status": "completed", '
        '"totals": {"M01": 10000000, "M03": 8000000}, '
        '"metric_ids": ["M01", "M03"], '
        '"period_or_as_of": {"start": "2026-02-01", "end": "2026-03-01", '
        '"tz": "Asia/Shanghai"}, "row_count": 8, "rows": [{"sku": "不锈'
    )
    with pytest.raises(json.JSONDecodeError):
        json.loads(cut)

    salvaged = salvage_json(cut)
    assert salvaged["status"] == "completed"
    assert salvaged["totals"] == {"M01": 10000000, "M03": 8000000}
    assert salvaged["metric_ids"] == ["M01", "M03"]
    assert salvaged["period_or_as_of"]["start"] == "2026-02-01"
    assert salvaged["summary_truncated"] is True


def test_the_salvage_ignores_text_that_is_not_json() -> None:
    assert salvage_json("[BUDGET_EXCEEDED] 调用预算耗尽") == {}
    assert salvage_json("") == {}


def test_json_like_recognizes_json_and_rejects_prose() -> None:
    assert is_json_like('{"a": 1}') is True
    assert is_json_like("  [1, 2]") is True
    assert is_json_like("M01=30000") is False
    assert is_json_like("") is False


# ---------------------------------------------------------------------------
# the registry wires the compaction in
# ---------------------------------------------------------------------------

def test_the_registry_publishes_a_parseable_summary() -> None:
    """The whole point: what the model and the UI receive must parse."""
    registry = ToolRegistry(enforce_policy=False)

    def big_tool() -> dict:
        return query_payload(metrics=6, rows=300, caliber_items=6, sql_len=900)

    registry.register(
        name="big",
        fn=big_tool,
        parameters={"type": "object", "properties": {}, "required": []},
    )
    obs = registry.invoke("big", {}, make_ctx(), "c1")
    assert obs.status == "ok"
    parsed = json.loads(obs.summary)
    assert parsed["status"] == "completed"
    assert parsed["totals"]["M01"] == 1000000


def test_a_string_tool_result_is_passed_through() -> None:
    registry = ToolRegistry(enforce_policy=False)
    registry.register(
        name="echo",
        fn=lambda: "M01=30000",
        parameters={"type": "object", "properties": {}, "required": []},
    )
    obs = registry.invoke("echo", {}, make_ctx(), "c2")
    assert obs.summary == "M01=30000"


def test_a_non_mapping_result_still_serializes() -> None:
    assert json.loads(_as_summary([1, 2, 3])) == [1, 2, 3]
    assert json.loads(_as_summary(42)) == 42


def test_compact_summary_keeps_the_shape_of_a_mapping() -> None:
    out = compact_summary({"a": 1, "b": [1, 2, 3]})
    assert json.loads(out) == {"a": 1, "b": [1, 2, 3]}
