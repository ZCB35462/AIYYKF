"""G1-B：企业查询 chart_hint（选图元信息）—— 形状元数据，不动聚合口径/数值。

规则：无 group_by 且单指标 → kpi；group_by 命中时间字段（metric.time_field，
month/year 标签粒度的时间字段同样算时间轴）→ trend；其余 → category；
has_negative 由数值判定；unit=首指标单位。assistant data 块原样透传。
"""

from __future__ import annotations

from pathlib import Path

from aiyykf.analysis.enterprise_assistant import answer
from aiyykf.analysis.enterprise_query import MetricSpec, derive_chart_hint, query
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget

PERIOD = {"start": "2026-02-01", "end": "2026-03-01"}


def _m(mid: str, unit: str, time_field, time_kind: str = "date") -> MetricSpec:
    return MetricSpec(
        id=mid, name=mid, unit=unit, time_field=time_field, agg="sum",
        table="t", column="v", time_kind=time_kind,
    )


def _fixture_db(tmp_path: Path) -> Path:
    import sqlite3

    db = tmp_path / "ent-chart.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute(
        'CREATE TABLE "ent_payment_received" ('
        '"回款编号" TEXT, "合同编号" TEXT, "客户编号" TEXT, "金额" INTEGER,'
        ' "应收日期" TEXT, "实收日期" TEXT, "状态" TEXT, "逾期天数" INTEGER)'
    )
    conn.executemany(
        'INSERT INTO "ent_payment_received" VALUES (?,?,?,?,?,?,?,?)',
        [
            ("r1", "c1", "u1", 10000, "2026-01-05", "2026-02-03", "已收", 0),
            ("r2", "c2", "u2", 5000, "2026-01-06", "2026-02-10", "已收", 5),
            ("r3", "c3", "u3", 2500, "2025-12-01", "2026-01-15", "已收", 0),
        ],
    )
    conn.execute(
        'CREATE TABLE "ent_expense_claim" ('
        '"报销编号" TEXT, "员工编号" TEXT, "部门编号" TEXT, "费用类别编号" TEXT,'
        ' "金额" INTEGER, "申请日期" TEXT, "状态" TEXT, "审批人" TEXT,'
        ' "付款日期" TEXT, "发票号码" TEXT)'
    )
    conn.executemany(
        'INSERT INTO "ent_expense_claim" VALUES (?,?,?,?,?,?,?,?,?,?)',
        [
            ("e1", "E1", "D01", "EC1", 120000, "2026-02-03", "已支付", "A1", "2026-02-05", "I1"),
            ("e2", "E2", "D02", "EC2", 30000, "2026-02-10", "已通过", "A1", "", "I2"),
        ],
    )
    conn.commit()
    conn.close()
    return db


def test_chart_hint_exact_keys_and_three_kinds() -> None:
    """三态：kpi/trend/category；键恰为 {kind,grain,has_negative,unit}。"""
    m1 = _m("a", "cent", "日期")
    shapes = [
        derive_chart_hint(group_by=[], dim_columns={}, metrics=[m1], rows=[], totals={"a": 1}),
        derive_chart_hint(
            group_by=["t"], dim_columns={"t": "日期"}, metrics=[m1],
            rows=[{"t": "2026-02", "a": 1}], totals={"a": 1},
        ),
        derive_chart_hint(
            group_by=["d"], dim_columns={"d": "部门"}, metrics=[m1],
            rows=[{"d": "D1", "a": 1}], totals={"a": 1},
        ),
    ]
    assert [s["kind"] for s in shapes] == ["kpi", "trend", "category"]
    for s in shapes:
        assert set(s) == {"kind", "grain", "has_negative", "unit"}


def test_month_grain_grouping_is_trend() -> None:
    """按月分组 → trend（metric.time_field 命中；grain ∈ month/year 报 month）。"""
    m = _m("nps", "score", "期间", time_kind="month")
    hint = derive_chart_hint(
        group_by=["period"], dim_columns={"period": "期间"}, metrics=[m],
        rows=[{"period": "2026-02", "nps": 40.0}], totals={"nps": 40.0},
    )
    assert hint["kind"] == "trend"
    assert hint["grain"] == "month"
    year_hint = derive_chart_hint(
        group_by=["month"], dim_columns={"month": "年份"},
        metrics=[_m("budget", "cent", "年份", time_kind="year")],
        rows=[], totals={},
    )
    assert year_hint["kind"] == "trend" and year_hint["grain"] == "year"


def test_department_grouping_is_category(tmp_path: Path) -> None:
    """部门分组 → category（真实查询接线）。"""
    db = _fixture_db(tmp_path)
    out = query("expense", ["claim_amount"], PERIOD, group_by=["department"], db_path=db)
    hint = out["chart_hint"]
    assert hint["kind"] == "category"
    assert hint["grain"] == "department"
    assert hint["unit"] == "cent"


def test_negative_values_set_has_negative() -> None:
    m = _m("a", "cent", None, time_kind="none")
    pos = derive_chart_hint(group_by=[], dim_columns={}, metrics=[m], rows=[{"a": 5}], totals={"a": 5})
    neg = derive_chart_hint(group_by=[], dim_columns={}, metrics=[m], rows=[{"a": -5}], totals={"a": -5})
    neg_total = derive_chart_hint(group_by=[], dim_columns={}, metrics=[m], rows=[{"a": 5}], totals={"a": -1})
    assert pos["has_negative"] is False
    assert neg["has_negative"] is True
    assert neg_total["has_negative"] is True


def test_single_period_single_metric_is_kpi(tmp_path: Path) -> None:
    """单期间单指标 → kpi（真实查询；正值数据 has_negative=False）。"""
    db = _fixture_db(tmp_path)
    out = query("sales_received", ["received_amount"], PERIOD, db_path=db)
    hint = out["chart_hint"]
    assert hint == {"kind": "kpi", "grain": "single", "has_negative": False, "unit": "cent"}


def test_existing_keys_and_values_unchanged(tmp_path: Path) -> None:
    """既有键与数值不变：chart_hint/dimension_labels 是纯新增键，totals/rows 与独立求和逐值一致。"""
    db = _fixture_db(tmp_path)
    out = query("sales_received", ["received_amount"], PERIOD, db_path=db)
    # K2 冻结记录更新：dimension_labels 为纯新增键（rows 仍是代码，数值断言不变）
    assert set(out) == {
        "run_id", "subject", "status", "rows", "totals", "unit", "labels",
        "subject_name", "period", "limitations", "source", "chart_hint",
        "dimension_labels",
    }
    # 独立 oracle：直接按期间语义求和（左闭右开，空实收日期不计）
    expect = sum(
        v for (v, d) in [(10000, "2026-02-03"), (5000, "2026-02-10"), (2500, "2026-01-15")]
        if "2026-02-01" <= d < "2026-03-01"
    )
    assert out["totals"] == {"received_amount": expect}
    assert out["unit"] == {"received_amount": "cent"}
    assert out["status"] == "completed"


def test_assistant_data_block_passes_chart_hint(tmp_path: Path) -> None:
    """assistant data 块透传 chart_hint（不改既有键）。"""
    db = _fixture_db(tmp_path)
    ctx = RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset({"employee"}),
        ),
        release_id="g1-b",
        trace_id="t-g1b",
        budget=Budget(),
    )
    out = answer(
        "2026-02-01 到 2026-03-01 的回款金额是多少？",
        ctx,
        database_path=db,
        corpus_dir=None,
    )
    data_block = (out.data if hasattr(out, "data") else out.get("data")) or {}
    facts = data_block.get("facts") or {}
    assert facts.get("chart_hint", {}).get("kind") == "kpi"
    assert {"totals", "unit", "period", "rows", "labels", "subject_name"} <= set(facts)
