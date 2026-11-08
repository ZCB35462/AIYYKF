"""The API must never ship a half-JSON tool summary to the frontend.

Why this file is separate from test_tool_summary_json.py
-------------------------------------------------------
That file pins the registry side (the summary is compacted on the value
level, so it is always valid JSON). This file pins the API side: even if a
summary arrives cut short from somewhere else, what leaves the API is still
something the frontend can parse.

The failure this guards against is the one that actually shipped: the
frontend received half a JSON string, JSON.parse threw, and the canvas
silently dropped the query. Because the drop was silent, it looked like a
product bug ("the attribution card never appears") rather than a transport
bug.
"""

from __future__ import annotations

import json

from aiyykf.api.analysis import _ensure_json_summary, _tool_summaries


def test_a_valid_summary_passes_through_unchanged() -> None:
    raw = json.dumps({"status": "completed", "totals": {"M01": 100}}, ensure_ascii=False)
    assert _ensure_json_summary(raw) == raw


def test_a_cut_summary_is_salvaged_into_valid_json() -> None:
    cut = (
        '{"result_id": "res-abc", "status": "completed", '
        '"totals": {"M01": 10000000, "M03": 8000000}, '
        '"metric_ids": ["M01", "M03"], '
        '"period_or_as_of": {"start": "2026-02-01", "end": "2026-03-01", '
        '"tz": "Asia/Shanghai"}, "row_count": 8, "rows": [{"sku": "不锈'
    )
    out = _ensure_json_summary(cut)
    parsed = json.loads(out)  # must not raise
    assert parsed["status"] == "completed"
    assert parsed["totals"]["M01"] == 10000000
    assert parsed["metric_ids"] == ["M01", "M03"]
    assert parsed["period_or_as_of"]["start"] == "2026-02-01"


def test_an_error_message_is_passed_through_untouched() -> None:
    """An error is not JSON and must not be turned into a fake query."""
    raw = "[BUDGET_EXCEEDED] 调用预算耗尽"
    assert _ensure_json_summary(raw) == raw
    raw2 = "简化数据模型暂不支持指标 M05（缺少对应事实列）"
    assert _ensure_json_summary(raw2) == raw2


def test_an_empty_summary_stays_empty() -> None:
    assert _ensure_json_summary("") == ""
    assert _ensure_json_summary(None) == ""


def test_the_api_summary_list_never_carries_cut_json() -> None:
    cut = (
        '{"result_id": "res-abc", "status": "completed", '
        '"totals": {"M01": 10000000}, "metric_ids": ["M01"], '
        '"period_or_as_of": {"start": "2026-02-01", "end": "2026-03-01"}, '
        '"rows": [{"sku": "不锈'
    )
    final = {
        "observations": [
            {"tool": "query_metrics", "status": "ok", "summary": cut},
            {"tool": "query_metrics", "status": "error", "summary": "boom"},
        ]
    }
    out = _tool_summaries(final)
    assert len(out) == 2
    json.loads(out[0]["summary"])  # must not raise
    assert out[0]["summary"].count('"M01"') >= 1
    assert out[1]["summary"] == "boom"
