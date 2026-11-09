"""M0-C03 单位元数据与图表正确性测试。

Global Constraints（13-M0 计划）：金额整数分；人数/件数/比例/时点余额按元数据，
不能统一除以 100；未知/缺失/零/未加工要区分。

本文件的参数表固定：
- M01 金额：存储整数分，展示层 ÷100 转元（计算链不提前换元）
- M04 订单数：单（不 ÷100）
- M05 客户数：人（不 ÷100）
- M14 库存类：件（不 ÷100）——Review Focus #3：库存件数/人数不得显示“元”
- M06 客单价（M01/M04 比值）：分母为零 → undefined/null，不是 0
"""

from __future__ import annotations

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.render import (
    ResultFact,
    format_metric_value,
    render_analysis,
)
from aiyykf.core.assets import catalog_path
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
        release_id="r",
        trace_id="t",
        budget=Budget(),
    )


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(catalog_path())


# 参数表：metric_id, 存储值(整数分/整数个/None), 期望 unit, 期望展示除数,
#                    期望展示文本, 期望展示状态
UNIT_CASES = [
    ("M01", 30000, "cent", 100, "300.00元", "ok"),  # 金额：分→元，仅展示层 ÷100
    ("M04", 12, "单", 1, "12单", "ok"),  # 订单数
    ("M05", 8, "人", 1, "8人", "ok"),  # 客户数
    ("M14", 500, "件", 1, "500件", "ok"),  # 库存类（实存量）
    ("M06", None, "cent", 100, None, "undefined"),  # 比值分母为零：undefined/null
]


@pytest.mark.parametrize(
    "metric_id, value, unit, divisor, display, state",
    UNIT_CASES,
)
def test_render_projects_unit_and_scale_from_catalog(
    catalog, metric_id, value, unit, divisor, display, state
) -> None:
    view = render_analysis(
        [ResultFact("res-1", metric_id, value)], [], make_ctx(), catalog=catalog
    )
    kpi = view.kpis[0]
    assert kpi["unit"] == unit
    assert kpi["display_divisor"] == divisor
    assert kpi["value_display"] == display
    assert kpi["display_state"] == state
    # 计算链原值不提前换元：金额仍是整数分
    assert kpi["value_cents"] == value
    if value is not None:
        assert isinstance(kpi["value_cents"], int)
    # Review Focus #3：件数/人数绝不能显示成“元”
    if unit in ("单", "人", "件"):
        assert "元" not in (kpi["value_display"] or "")


def test_computation_chain_keeps_integer_cents(catalog) -> None:
    """展示层才 ÷100；KPI/表/图里的计算链仍是整数分。"""
    view = render_analysis(
        [
            ResultFact("res-1", "M01", 30000),
            ResultFact("res-2", "M04", 12),
        ],
        [],
        make_ctx(),
        catalog=catalog,
    )
    assert view.kpis[0]["value_cents"] == 30000
    assert view.kpis[0]["value_display"] == "300.00元"
    assert view.table_rows[0]["value_cents"] == 30000
    assert view.chart["series"][0]["data"] == [30000, 12]


def test_zero_denominator_ratio_is_undefined_not_zero(catalog) -> None:
    """M06 = M01/M04；M04=0 时比值不适用 —— undefined/null，不得遮错成 0。"""
    undefined = render_analysis(
        [ResultFact("res-1", "M06", None)], [], make_ctx(), catalog=catalog
    )
    assert undefined.kpis[0]["value_cents"] is None
    assert undefined.kpis[0]["value_display"] is None
    assert undefined.kpis[0]["display_state"] == "undefined"

    zero = render_analysis(
        [ResultFact("res-2", "M06", 0)], [], make_ctx(), catalog=catalog
    )
    assert zero.kpis[0]["value_display"] == "0.00元"
    assert zero.kpis[0]["display_state"] == "ok"


def test_missing_unit_is_unknown_not_money(catalog) -> None:
    """catalog 缺明确单位时明确 unknown，不冒充金额。"""
    out = format_metric_value("M99", 123, catalog)
    assert out["unit"] == "unknown"
    assert out["display_state"] == "unknown_unit"
    assert out["display_divisor"] == 1
    assert "元" not in out["value_display"]

    bare = format_metric_value("M01", 30000, None)
    assert bare["unit"] == "unknown"
    assert bare["display_state"] == "unknown_unit"
    assert "元" not in bare["value_display"]


def test_format_metric_value_matches_render_kpi_projection(catalog) -> None:
    fact = ResultFact("res-1", "M01", 30000)
    kpi = render_analysis([fact], [], make_ctx(), catalog=catalog).kpis[0]
    formatted = format_metric_value("M01", 30000, catalog)
    for key in ("unit", "display_unit", "display_divisor", "value_display", "display_state"):
        assert kpi[key] == formatted[key], key


def test_chart_projects_units_and_never_mixes_axis(catalog) -> None:
    single = render_analysis(
        [ResultFact("res-1", "M01", 30000)], [], make_ctx(), catalog=catalog
    )
    assert single.chart["unit"] == "cent"
    assert single.chart["display_unit"] == "yuan"
    assert single.chart["axis_policy"] == "single_unit"

    count = render_analysis(
        [ResultFact("res-1", "M14", 500)], [], make_ctx(), catalog=catalog
    )
    assert count.chart["unit"] == "件"
    assert count.chart["display_unit"] == "件"

    mixed = render_analysis(
        [ResultFact("res-1", "M01", 30000), ResultFact("res-2", "M14", 500)],
        [],
        make_ctx(),
        catalog=catalog,
    )
    assert mixed.chart["unit"] == "mixed"
    assert mixed.chart["display_unit"] is None
    assert mixed.chart["axis_policy"] == "mixed_units_no_shared_axis"


def test_render_projects_units_without_explicit_catalog() -> None:
    """旧调用不带 catalog 也从目录投影单位（api/analysis.py 的调用方式）。"""
    view = render_analysis([ResultFact("res-1", "M05", 8)], [], make_ctx())
    assert view.kpis[0]["unit"] == "人"
    assert view.kpis[0]["value_display"] == "8人"


def test_every_catalog_metric_has_a_known_unit(catalog) -> None:
    """目录里每个指标都要有明确单位 —— 缺单位就是没写完。"""
    for mid in catalog.metric_ids:
        spec = catalog.unit_of(mid)
        assert spec.known, mid
        assert spec.display, mid
        assert spec.display_divisor in (1, 100), mid


def test_result_fact_unit_fallback_for_uncatalogued_metric(catalog) -> None:
    """结果事实可带可选 unit；目录查不到时用它兜底，仍不冒充金额。"""
    view = render_analysis(
        [ResultFact("res-1", "X99", 7, unit="件")], [], make_ctx(), catalog=catalog
    )
    assert view.kpis[0]["unit"] == "件"
    assert view.kpis[0]["value_display"] == "7件"
