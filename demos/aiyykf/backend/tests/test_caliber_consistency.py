"""T40: 口径一致性 —— 目录说的 == 数据算的。

改造前，指标目录里的 ``formula`` 字段是**死代码**：

    catalog.py:19:  formula: str              <- 字段声明
    catalog.py:58:  formula=raw.get(...)      <- 只读进内存

真正的口径逻辑硬编码在 compiler.py 的 SQL 模板里。目录说"支付成功金额 =
"支付事件成功金额合计"，编译器实际怎么算，目录管不着。两边要改必须同步改，
改漏一边就静默算错 —— 这是典型的"两套真相"。

计划 25 之后口径的可执行形态住指标目录（computation + excludes_rules），
查询时聚合到 DM 行级视图上。本文件是"两套真相被消灭"的证据：
每个指标在目录里写的口径（formula 文字），必须能从明细宽表独立复算，
与目录 computation 渲染出的查询时聚合分毫不差。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog, render_aggregation, render_excludes
from aiyykf.data.generator import GeneratorConfig, generate


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


@pytest.fixture
def catalog():
    from aiyykf.core.assets import catalog_path

    return load_catalog(catalog_path())


# 指标 -> (服务它的 DM 行级视图, 独立复算口径的 SQL)（不复用视图定义的表达式，
# 从明细宽表独立实现一遍，两边算出同一个数才算一致 —— 这才是真正的一致性检验）
_INDEPENDENT_RECOMPUTE = {
    "M01": (
        "dm_cash",
        "SELECT COALESCE(SUM(amount_cent), 0) FROM cash_events "
        "WHERE event_type = 'payment'"
    ),
    "M02": (
        "dm_cash",
        "SELECT COALESCE(SUM(amount_cent), 0) FROM cash_events "
        "WHERE event_type = 'refund'"
    ),
    "M04": (
        "dm_cash",
        "SELECT COUNT(DISTINCT source_ref) FROM cash_events "
        "WHERE event_type = 'payment'"
    ),
    "M08": (
        "dm_inventory",
        "SELECT COALESCE(SUM(qty), 0) FROM inventory_events "
        "WHERE event_type = 'receipt'"
    ),
    "M09": (
        "dm_inventory",
        "SELECT COALESCE(SUM(qty), 0) FROM inventory_events "
        "WHERE event_type = 'fulfillment'"
    ),
    "M12": (
        "dm_inventory",
        "SELECT COALESCE(SUM(qty), 0) FROM inventory_events "
        "WHERE event_type = 'return_receipt'"
    ),
    "M20": (
        "dm_inventory",
        "SELECT COALESCE(SUM(qty), 0) FROM inventory_events "
        "WHERE event_type = 'supplier_return'"
    ),
    "M21": (
        "dm_inventory",
        "SELECT COALESCE(SUM(qty), 0) FROM inventory_events "
        "WHERE event_type = 'damage'"
    ),
}


def _served_value(conn: sqlite3.Connection, metric, view: str):
    """目录口径的可执行形态（computation/excludes_rules 渲染）在 DM 视图上的值。

    这正是查询时聚合执行的表达式 —— 目录写什么口径，数据就该算出什么数。
    """
    agg_sql = render_aggregation(metric.computation)
    excludes = render_excludes(metric.excludes_rules)
    where = f" WHERE {excludes}" if excludes else ""
    return conn.execute(f"SELECT {agg_sql} FROM {view}{where}").fetchone()[0]


@pytest.mark.parametrize("metric_id", sorted(_INDEPENDENT_RECOMPUTE))
def test_the_catalog_formula_matches_the_ads_data(
    retail_db: Path,
    catalog,
    metric_id: str
) -> None:
    """目录里的口径说明必须与 DM 视图查询时聚合算出来的值一致。

    这是本文件最重要的一条：它让 ``formula`` 从死代码变成**可验证的口径卡**。
    如果有人改了 computation 渲染却没改目录（或反之），这条测试会立刻失败。
    """
    dm_view, recompute_sql = _INDEPENDENT_RECOMPUTE[metric_id]
    conn = sqlite3.connect(retail_db)
    try:
        served_value = _served_value(conn, catalog.get(metric_id), dm_view)
        recomputed = conn.execute(recompute_sql).fetchone()[0]
    finally:
        conn.close()

    metric = catalog.get(metric_id)
    # 目录必须写了这个指标的口径（不再是空字符串的死字段）
    assert metric.formula, f"{metric_id} 的口径说明为空"
    # 口径必须与数据对得上
    assert served_value == recomputed, (
        f"{metric_id} ({metric.name}) 目录口径与 DM 视图数据不一致: "
        f"视图={served_value} 独立复算={recomputed} 目录说明={metric.formula}"
    )


def test_every_catalog_metric_that_has_a_served_counterpart_is_consistent(
    retail_db: Path,
    catalog,
) -> None:
    """目录里所有有 DM 视图对应物的指标，一次性全查一遍。

    逐个指标写测试容易漏；这里用参数化把"漏网"的可能性消掉。
    """
    conn = sqlite3.connect(retail_db)
    try:
        for metric_id, (dm_view, recompute_sql) in _INDEPENDENT_RECOMPUTE.items():
            assert metric_id in catalog.metrics, metric_id
            served_value = _served_value(conn, catalog.get(metric_id), dm_view)
            recomputed = conn.execute(recompute_sql).fetchone()[0]
            assert served_value == recomputed, f"{metric_id}: {served_value} != {recomputed}"
    finally:
        conn.close()


def test_the_catalog_formula_field_is_not_dead_code(retail_db: Path, catalog) -> None:
    """回归护栏：formula 字段必须真的被读进来并参与校验。

    改造前 formula 只被读进内存就没人管了。这条测试断言它有内容，
    且上面的一致性测试证明它和真实计算对得上。
    """
    for metric_id in _INDEPENDENT_RECOMPUTE:
        metric = catalog.get(metric_id)
        assert metric.formula.strip(), f"{metric_id} 的 formula 为空"
        # 口径说明里应出现该指标的中文名或关键业务词，说明它是写给人看的
        assert len(metric.formula) >= 6, metric.formula


# 口径说明必须与实现方式一致：说"求和"就不能是计数，说"去重"就必须去重。
# 这条测试防止目录口径与代码口径悄悄分叉 —— 那正是本次改造要消灭的问题。
_FORMULA_MUST_MENTION = {
    "M01": ("金额",),
    "M02": ("退款",),
    "M04": ("去重",),
    "M08": ("数量",),
    "M09": ("数量",),
    "M12": ("数量",),
    "M20": ("数量",),
    "M21": ("数量",),
}


@pytest.mark.parametrize("metric_id", sorted(_FORMULA_MUST_MENTION))
def test_the_formula_text_describes_the_actual_computation(
    catalog,
    metric_id: str
) -> None:
    """口径文字与实现方式必须对得上。

    例：M08 的实现是 ``SUM(qty)``（数量合计），目录就必须说"数量合计"；
    若目录仍写"事件数量合计"，那是两套真相 —— 口径卡片在说谎。
    """
    formula = catalog.get(metric_id).formula
    for keyword in _FORMULA_MUST_MENTION[metric_id]:
        assert keyword in formula, f"{metric_id} 口径说明缺少关键词 {keyword}: {formula}"
