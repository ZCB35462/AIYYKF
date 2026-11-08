"""T36: 跨期对比 + 单据下钻 + MCP 工具面。

**旧账清单**（02 计划承诺过但一直没实现）：
- `compare_periods` —— 全库零命中
- `get_records` —— 全库零命中
- `record_refs` —— 只在契约里声明，无填充路径
- MCP 未暴露 `find_metric_periods`

Oracle rule: expected totals come from test-side SQL over raw events only.
Do NOT import the compiler/executor to compute expected values.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.compare import (
    ComparisonResult,
    PeriodComparison,
    make_compare_periods_tool,
    make_get_records_tool,
)
from aiyykf.analysis.executor import query_metrics
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccessDenied, Identity
from aiyykf.core.settings import Budget
from aiyykf.data.fixtures import build_fixture


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def catalog():
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    return load_catalog(path)


def _ctx(user_id: str = "ops_east", caps: frozenset[str] | None = None) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id=user_id,
            capabilities=caps if caps is not None else frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-compare-1",
        budget=Budget(),
    )


@pytest.fixture
def toy_db(tmp_path) -> Path:
    manifest = build_fixture("toy-lifecycle-v1", tmp_path)
    return manifest.database_path


@pytest.fixture
def demo_db(tmp_path) -> Path:
    """零售演示数据集 —— 跨两个月，跨版本。"""
    manifest = build_fixture("retail-demo-v1", tmp_path)
    return manifest.database_path


def _next_month(month: str) -> str:
    year, mon = month.split("-")
    mon = int(mon)
    if mon == 12:
        return f"{int(year) + 1}-01-01"
    return f"{year}-{mon + 1:02d}-01"


def _oracle_cash_by_month(database_path: Path) -> dict[str, int]:
    """Test-side SQL: payment amount per calendar month (cents)."""
    conn = sqlite3.connect(database_path)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT substr(occurred_at, 1, 7) AS ym, "
            "COALESCE(SUM(amount_cent), 0) "
            "FROM cash_events WHERE event_type = 'payment' "
            "GROUP BY ym ORDER BY ym"
        )
        return {str(r[0]): int(r[1]) for r in cur.fetchall()}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# compare_periods
# ---------------------------------------------------------------------------

def test_compare_periods_matches_the_independent_oracle(demo_db, catalog) -> None:
    """差值必须等于测试侧 SQL 独立算出来的差值。"""
    ctx = _ctx()
    tool = make_compare_periods_tool(
        ctx=ctx,
        database_path=demo_db,
        dataset_id="retail-demo-v1",
        catalog=catalog,
    )
    months = _oracle_cash_by_month(demo_db)
    assert len(months) >= 2, "toy fixture should span at least two months"

    keys = sorted(months)
    base_month, current_month = keys[0], keys[1]
    base_value = months[base_month]
    current_value = months[current_month]
    # 两期用整月区间（左闭右开）

    out = tool(
        base_period={"start": f"{base_month}-01", "end": _next_month(base_month)},
        current_period={"start": f"{current_month}-01", "end": _next_month(current_month)},
        metric_ids=["M01"],
    )
    assert out["ok"] is True
    comparison = out["comparisons"][0]
    assert comparison["metric_id"] == "M01"
    assert comparison["base_value"] == base_value
    assert comparison["current_value"] == current_value
    assert comparison["delta"] == current_value - base_value


def test_a_comparison_without_a_caliber_drift_is_comparable(toy_db, catalog) -> None:
    ctx = _ctx()
    tool = make_compare_periods_tool(
        ctx=ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    out = tool(
        base_period={"start": "2026-01-01", "end": "2026-02-01"},
        current_period={"start": "2026-02-01", "end": "2026-03-01"},
        metric_ids=["M01"],
    )
    assert out["comparable"] is True
    assert out["drift_warnings"] == []


def test_a_caliber_drift_blocks_the_delta_and_offers_three_ways_out(
    toy_db, catalog, monkeypatch
) -> None:
    """**版本不同 → 不给差值**，只给警告和三条出路。

    这是 drift.py 的核心契约：差值在两种口径之间没有意义。
    """
    ctx = _ctx()
    tool = make_compare_periods_tool(
        ctx=ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )

    # 让两期解析出不同的口径版本 —— 这是「口径在期间之间变更过」。
    original = query_metrics

    def _fake_query(spec, ctx_, **kwargs):
        res = original(spec, ctx_, **kwargs)
        res.metric_versions = {"M01": "1.0.0" if spec["period"]["start"] < "2026-02-01" else "2.0.0"}
        return res

    monkeypatch.setattr("aiyykf.analysis.compare.query_metrics", _fake_query)

    out = tool(
        base_period={"start": "2026-01-01", "end": "2026-02-01"},
        current_period={"start": "2026-02-01", "end": "2026-03-01"},
        metric_ids=["M01"],
    )
    assert out["comparable"] is False
    assert out["blocked_reason"]
    assert len(out["drift_warnings"]) == 1
    warning = out["drift_warnings"][0]
    assert warning["blocks_comparison"] is True
    assert len(warning["options"]) == 3
    assert {o["key"] for o in warning["options"]} == {
        "recompute_new",
        "recompute_old",
        "annotate",
    }
    # 差值必须是 None —— 不能给一个没有意义的数
    assert out["comparisons"][0]["delta"] is None
    assert out["comparisons"][0]["ratio"] is None


def test_compare_periods_refuses_an_identity_without_the_capability(
    toy_db, catalog
) -> None:
    ctx = _ctx(user_id="content_editor", caps=frozenset({"edit_documents"}))
    tool = make_compare_periods_tool(
        ctx=ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    with pytest.raises(AccessDenied):
        tool(
            base_period={"start": "2026-01-01", "end": "2026-02-01"},
            current_period={"start": "2026-02-01", "end": "2026-03-01"},
            metric_ids=["M01"],
        )


def test_compare_periods_rejects_the_same_period_twice(toy_db, catalog) -> None:
    ctx = _ctx()
    tool = make_compare_periods_tool(
        ctx=ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    out = tool(
        base_period={"start": "2026-01-01", "end": "2026-02-01"},
        current_period={"start": "2026-01-01", "end": "2026-02-01"},
        metric_ids=["M01"],
    )
    assert out["ok"] is False
    assert out["code"] == "SAME_PERIOD"


def test_a_zero_base_period_yields_no_ratio(toy_db, catalog) -> None:
    """基期为 0 时比值无意义 —— 差值仍然给。"""
    comparison = PeriodComparison(
        metric_id="M01",
        metric_name="支付金额",
        base_value=0,
        current_value=100,
    )
    assert comparison.ratio is None
    assert comparison.delta == 100


def test_the_comparison_result_serializes_without_a_hidden_field() -> None:
    comparison = PeriodComparison(
        metric_id="M01",
        metric_name="支付金额",
        base_value=100,
        current_value=150,
        base_version="1.0.0",
        current_version="1.0.0",
    )
    result = ComparisonResult(
        base_result_id="res-a",
        current_result_id="res-b",
        comparisons=(comparison,),
    )
    payload = result.as_dict()
    assert payload["comparable"] is True
    assert payload["comparisons"][0]["delta"] == 50
    assert payload["comparisons"][0]["ratio"] == 1.5


# ---------------------------------------------------------------------------
# get_records —— record_refs 下钻
# ---------------------------------------------------------------------------

def _run_a_query(ctx, toy_db, catalog, **kw):
    return query_metrics(
        {
            "metric_ids": ["M01"],
            "period": {"start": "2026-01-01", "end": "2026-03-01"},
            **kw,
        },
        ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )


def test_a_query_result_now_carries_record_refs(toy_db, catalog) -> None:
    """**record_refs 以前只是个字段声明，从没有填充路径。**"""
    ctx = _ctx()
    result = _run_a_query(ctx, toy_db, catalog)
    assert result.record_refs, "record_refs 应该被真正填充"
    assert all(isinstance(r, str) and r for r in result.record_refs)


def test_get_records_returns_the_underlying_documents(toy_db, catalog) -> None:
    ctx = _ctx()
    result = _run_a_query(ctx, toy_db, catalog)
    tool = make_get_records_tool(ctx=ctx, database_path=toy_db, results={result.result_id: result})
    out = tool(result_id=result.result_id)
    assert out["ok"] is True
    assert out["count"] > 0
    for record in out["records"]:
        assert "event_id" in record
        assert "amount_cent" in record
        assert "occurred_at" in record


def test_get_records_does_not_leak_the_source_ref_without_the_capability(
    toy_db, catalog
) -> None:
    """**越权字段根本不查** —— 不是查出来再过滤。

    查出来再过滤的风险是过滤逻辑写漏了。
    """
    ctx = _ctx(caps=frozenset({"run_analysis"}))
    result = _run_a_query(ctx, toy_db, catalog)
    tool = make_get_records_tool(ctx=ctx, database_path=toy_db, results={result.result_id: result})
    out = tool(result_id=result.result_id)
    assert out["records"]
    for record in out["records"]:
        assert "source_ref" not in record


def test_get_records_reveals_the_source_ref_to_a_technical_reviewer(
    toy_db, catalog
) -> None:
    ctx = _ctx(
        user_id="technical_reviewer",
        caps=frozenset({"run_analysis", "view_technical_meta"}),
    )
    result = _run_a_query(ctx, toy_db, catalog)
    tool = make_get_records_tool(ctx=ctx, database_path=toy_db, results={result.result_id: result})
    out = tool(result_id=result.result_id)
    assert out["records"]
    assert any("source_ref" in record for record in out["records"])


def test_get_records_refuses_a_result_from_another_run(toy_db, catalog) -> None:
    """**别人的 result_id 拿不到** —— 下钻必须绑定本次 run。"""
    ctx = _ctx()
    result = _run_a_query(ctx, toy_db, catalog)
    # 另一个 run（trace_id 不同），拿到同一个 result_id
    other = RequestContext(
        identity=ctx.identity,
        release_id="rel-1",
        trace_id="t-another-run",
        budget=Budget(),
    )
    tool = make_get_records_tool(
        ctx=other, database_path=toy_db, results={result.result_id: result}
    )
    out = tool(result_id=result.result_id)
    assert out["ok"] is False
    assert out["code"] == "RESULT_NOT_OWNED"


def test_get_records_refuses_an_unknown_result(toy_db) -> None:
    ctx = _ctx()
    tool = make_get_records_tool(ctx=ctx, database_path=toy_db, results={})
    out = tool(result_id="res-does-not-exist")
    assert out["ok"] is False
    assert out["code"] == "RESULT_NOT_FOUND"


def test_get_records_pages_with_a_cursor(toy_db, catalog) -> None:
    ctx = _ctx()
    result = _run_a_query(ctx, toy_db, catalog)
    tool = make_get_records_tool(ctx=ctx, database_path=toy_db, results={result.result_id: result})
    first = tool(result_id=result.result_id, limit=1)
    assert first["count"] <= 1
    if first["next_cursor"]:
        second = tool(
            result_id=result.result_id, limit=1, cursor=first["next_cursor"]
        )
        assert second["ok"] is True
        if first["records"] and second["records"]:
            assert first["records"][0]["event_id"] != second["records"][0]["event_id"]


def test_the_drill_down_cannot_exceed_the_authorized_region(tmp_path) -> None:
    """**下钻不可能超出授权范围** —— 它复用主查询同一份 WHERE。"""
    manifest = build_fixture("retail-demo-v1", tmp_path)
    catalog = load_catalog(
        Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    )
    conn = sqlite3.connect(manifest.database_path)
    try:
        regions = [r[0] for r in conn.execute("SELECT DISTINCT region_code FROM cash_events")]
    finally:
        conn.close()
    if len(regions) < 2:
        pytest.skip("toy fixture has a single region")

    scoped = RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({regions[0]}),
        ),
        release_id="rel-1",
        trace_id="t-scope-1",
        budget=Budget(),
    )
    result = _run_a_query(scoped, manifest.database_path, catalog)
    if not result.record_refs:
        pytest.skip("no records in scope")

    tool = make_get_records_tool(
        ctx=scoped, database_path=manifest.database_path, results={result.result_id: result}
    )
    out = tool(result_id=result.result_id, limit=100)
    conn = sqlite3.connect(manifest.database_path)
    try:
        for record in out["records"]:
            region = conn.execute(
                "SELECT region_code FROM cash_events WHERE event_id = ?",
                (record["event_id"],),
            ).fetchone()[0]
            assert region in (regions[0], "CN-ALL")
    finally:
        conn.close()
