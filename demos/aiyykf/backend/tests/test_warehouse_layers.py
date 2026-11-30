"""明细宽表 + DM 行级视图形态（计划 25 终态）：表存在、有数据、宽表↔查询聚合对拍。

验收锚点（2026-11-22 终态，计划 25 查询时聚合收敛后）：

- 明细宽表 cash_events/inventory_events + dim_* 四维表 + dataset_manifest 真实存在；
  DM 视图只有 dm_cash / dm_inventory 两条**行级**视图（不聚合）
- ods_/dwd_/dws_/ads_ 与 caliber_* 残留即失败（REMOVED_TABLES 反删断言）
- 宽表↔查询聚合独立对拍：dm 视图行数 = 宽表行数（行级拷贝）；
  指标查询 totals == 明细宽表独立求和值（口径排除生效，查询时聚合）
- 口径版本不在视图/行里：行级视图无 caliber_version 列，
  版本标签来自 ValidatedSpec.metric_versions（恒为目录当前版，单版无拆分）
- 改口径 = 改指标目录（excludes_rules）：数字跟着变，事实行纹丝不动
- 编译器生成的 SQL 只出现已发布 DM 视图名，不出现宽表/口径表/维表名

注意：这些测试直接断言「口径住在目录里、数在宽表里」，不是断言文字描述。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.compiler import (
    CHATBI_VIEWS,
    DM_CASH_VIEW,
    DM_INVENTORY_VIEW,
    compile_query,
)
from aiyykf.analysis.executor import query_metrics
from aiyykf.analysis.query_spec import QuerySpec, validate_spec
from aiyykf.core.assets import catalog_path
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate

WIDE_TABLES = (
    "cash_events",
    "inventory_events",
)
DIM_TABLES = (
    "dim_region",
    "dim_branch",
    "dim_store",
    "dim_sku",
)
META_TABLES = ("dataset_manifest",)
# 已删除的加工链（2026-11-22）：ODS 拷贝、DWS 无下游、DWD/ADS 并入宽表+视图。
# 计划 25：caliber_* 口径表也已删 —— 口径的可执行形态在指标目录
# （computation + excludes_rules），库里不再住口径。
REMOVED_TABLES = (
    "ods_cash_events",
    "ods_inventory_events",
    "ods_dim_region",
    "ods_dim_branch",
    "ods_dim_store",
    "ods_dim_sku",
    "dws_cash_daily_dim",
    "dws_inventory_daily_dim",
    "dwd_cash_fact",
    "dwd_inventory_fact",
    "ads_cash_metric",
    "ads_inventory_metric",
    "caliber_change_points",
    "caliber_excludes",
    "caliber_settings",
)

# 全量对拍窗口（覆盖 retail-demo 全部业务日期）
ALL_TIME = {"start": "2026-01-01", "end": "2026-12-31", "tz": "Asia/Shanghai"}
FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    )
    return manifest.database_path


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-wide",
        budget=Budget(),
    )


def _catalog():
    return load_catalog(catalog_path())


# --- 形态存在 --------------------------------------------------------------


def test_the_data_tables_exist_in_sqlite_master(retail_db: Path) -> None:
    conn = sqlite3.connect(retail_db)
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
    finally:
        conn.close()
    for table in (*WIDE_TABLES, *DIM_TABLES, *META_TABLES):
        assert table in names, table
    for view in CHATBI_VIEWS:
        assert view in views, view
    # 加工链与口径表已删：残留即收口回退。
    for table in REMOVED_TABLES:
        assert table not in names, f"{table} 应已从 schema 移除"


def test_every_table_has_data(retail_db: Path) -> None:
    conn = sqlite3.connect(retail_db)
    try:
        for table in (*WIDE_TABLES, *DIM_TABLES, *META_TABLES):
            count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            assert count > 0, f"{table} 是空表"
    finally:
        conn.close()


# --- 宽表 ↔ 视图行数对拍（行级拷贝，不聚合）--------------------------------


def test_dm_view_row_counts_match_the_wide_tables(retail_db: Path) -> None:
    """dm 视图是明细宽表的行级拷贝 —— 行数必须分毫不差。

    计划 25 R1：视图只裁列 + 计算列（business_date/归属），**不聚合**；
    聚合由编译器查询时生成。所以「视图行数 = 宽表行数」是形态硬锚。
    """
    conn = sqlite3.connect(retail_db)
    try:
        cash_wide = conn.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0]
        cash_view = conn.execute("SELECT COUNT(*) FROM dm_cash").fetchone()[0]
        inv_wide = conn.execute("SELECT COUNT(*) FROM inventory_events").fetchone()[0]
        inv_view = conn.execute("SELECT COUNT(*) FROM dm_inventory").fetchone()[0]
    finally:
        conn.close()
    assert cash_view == cash_wide, f"dm_cash={cash_view} cash_events={cash_wide}"
    assert inv_view == inv_wide, f"dm_inventory={inv_view} inventory_events={inv_wide}"


# --- 宽表 ↔ 查询聚合独立对拍 -------------------------------------------------


def _independent_sum(conn: sqlite3.Connection, metric_id: str) -> int:
    """从明细宽表独立求和（手写口径语义，不走编译器）。

    与目录口径一字不差：金额/数量按事件类型 CASE 求和、单数按去重计数；
    结构化排除（source_ref NOT LIKE 'test-%'）同样生效 —— 两套算法必须重合。
    """
    excl = " AND source_ref NOT LIKE 'test-%'"
    if metric_id == "M01":
        sql = (
            "SELECT COALESCE(SUM(amount_cent), 0) FROM cash_events "
            "WHERE event_type = 'payment'" + excl
        )
    elif metric_id == "M02":
        sql = (
            "SELECT COALESCE(SUM(amount_cent), 0) FROM cash_events "
            "WHERE event_type = 'refund'" + excl
        )
    elif metric_id == "M04":
        sql = (
            "SELECT COUNT(DISTINCT source_ref) FROM cash_events "
            "WHERE event_type = 'payment'" + excl
        )
    elif metric_id == "M08":
        sql = (
            "SELECT COALESCE(SUM(qty), 0) FROM inventory_events "
            "WHERE event_type = 'receipt'"
        )
    else:  # pragma: no cover — 参数化名单封闭
        raise AssertionError(f"未定义独立求和口径: {metric_id}")
    return conn.execute(sql).fetchone()[0]


@pytest.mark.parametrize("metric_id", ["M01", "M02", "M04", "M08"])
def test_query_totals_equal_the_independent_detail_sum(
    retail_db: Path, metric_id: str
) -> None:
    """查询时聚合的 totals 必须等于从明细宽表独立求和出来的值。

    这是「两套真相被消灭」的证据：口径的可执行形态在指标目录
    （computation/excludes_rules → 编译器渲染），查询只是它的一次执行 ——
    所以查询聚合和明细重算必须分毫不差。
    """
    if metric_id == "M08":
        # Product inventory needs a governed location/SKU mapping; preserve this oracle.
        with sqlite3.connect(retail_db) as conn:
            conn.execute("CREATE TABLE dim_location(location_code TEXT PRIMARY KEY, region_code TEXT)")
            conn.execute("INSERT INTO dim_location SELECT DISTINCT location_id, region_code FROM inventory_events")
            conn.execute("INSERT OR IGNORE INTO dim_sku SELECT DISTINCT sku_id, sku_id, 'fixture' FROM inventory_events")
    result = query_metrics(
        {"metric_ids": [metric_id], "period": ALL_TIME},
        _ctx(),
        database_path=retail_db,
        dataset_id="retail",
    )
    conn = sqlite3.connect(retail_db)
    try:
        detail = _independent_sum(conn, metric_id)
    finally:
        conn.close()
    assert result.totals[metric_id] == detail, (
        f"{metric_id}: query={result.totals[metric_id]} detail={detail}"
    )


# --- 归属口径点落在行级视图上 ------------------------------------------------


def test_cash_view_exposes_the_attribution_columns(retail_db: Path) -> None:
    """归属口径列在 dm_cash 行级视图透出 —— 由视图的计算列给出，非空。

    计划 25：caliber_version 不在视图/行里；归属（attributed_period /
    attributed_date）与 business_date 是视图计算列，行行有值。
    """
    conn = sqlite3.connect(retail_db)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(dm_cash)")}
        assert "attributed_period" in cols
        assert "attributed_date" in cols
        assert "business_date" in cols
        assert "caliber_version" not in cols
        nulls = conn.execute(
            "SELECT COUNT(*) FROM dm_cash "
            "WHERE attributed_date IS NULL OR attributed_date = ''"
        ).fetchone()[0]
    finally:
        conn.close()
    assert nulls == 0


# --- 编译器只读 DM 视图（D0 Task 3）-------------------------------------


def _compile(retail_db: Path, **spec_kwargs):
    conn = sqlite3.connect(retail_db)
    try:
        # D0 Task 3：编译器探测 DM 视图列（key 缺失 = 视图不存在 → DM_UNAVAILABLE）
        cols = {}
        for view in sorted(CHATBI_VIEWS):
            cols[view] = frozenset(
                r[1] for r in conn.execute(f"PRAGMA table_info({view})")
            )
    finally:
        conn.close()
    spec = QuerySpec(**spec_kwargs)
    validated = validate_spec(spec, _ctx())
    return compile_query(validated, fact_columns=cols)


def test_the_compiler_only_reads_the_dm_views(retail_db: Path) -> None:
    """生成的 SQL 只出现已发布 DM 视图名，不出现宽表/口径表/物理表。

    这是"ChatBI 只读口径唯一出口"的硬约束（D0 Task 3 起出口是 DM 视图）：
    把 LLM 直接指向明细宽表是 8 成 ChatBI 翻车的原因 ——
    口径必须收敛到已发布消费视图（查询时聚合在 SQL 里，不在库里）。
    """
    queries = _compile(
        retail_db,
        metric_ids=["M01"],
        period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
    )
    assert queries, "编译结果为空"
    for query in queries:
        assert query.layer == "dm", query.layer
        assert DM_CASH_VIEW in query.sql, query.sql
        assert "cash_events" not in query.sql, query.sql
        assert "inventory_events" not in query.sql, query.sql
        assert "caliber_" not in query.sql, query.sql
        assert "dim_" not in query.sql, query.sql


def test_inventory_queries_also_read_dm(retail_db: Path) -> None:
    queries = _compile(
        retail_db,
        metric_ids=["M08"],
        period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
    )
    for query in queries:
        assert query.layer == "dm", query.layer
        assert DM_INVENTORY_VIEW in query.sql, query.sql
        assert "inventory_events" not in query.sql


# --- 改口径 = 改指标目录的定义，事实不动 -------------------------------------


def test_changing_the_caliber_moves_numbers_not_facts(retail_db: Path) -> None:
    """改目录排除条款：查询数字立刻变，事实行数纹丝不动。

    计划 25：口径的可执行形态在指标目录（excludes_rules），
    改口径 = 换一份目录，不需要"重算"任何事实。这里把 M02 的排除条款
    改成排掉 ord-d0202 前缀 —— 2 月退款从 2,000,000 掉到 400,000
    （只剩 ord-d0103 那笔），事实行数一动不动。
    """
    from dataclasses import replace

    from aiyykf.analysis.catalog import MetricCatalog

    conn = sqlite3.connect(retail_db)
    try:
        before_facts = conn.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0]
    finally:
        conn.close()

    before = query_metrics(
        {"metric_ids": ["M02"], "period": FEB},
        _ctx(),
        database_path=retail_db,
        dataset_id="retail",
    )
    assert before.totals["M02"] == 2_000_000  # 手算：2 月退款全量

    m02 = replace(
        _catalog().get("M02"), excludes_rules={"exclude_source_prefixes": ("ord-d0202",)}
    )
    custom = MetricCatalog(
        version="metrics-v1-custom",
        timezone="Asia/Shanghai",
        metrics={**_catalog().metrics, "M02": m02},
    )
    after = query_metrics(
        {"metric_ids": ["M02"], "period": FEB},
        _ctx(),
        database_path=retail_db,
        dataset_id="retail",
        catalog=custom,
    )
    assert after.totals["M02"] == 400_000  # 手算：排掉 ord-d0202 后只剩 e-aft-d200

    conn = sqlite3.connect(retail_db)
    try:
        after_facts = conn.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0]
    finally:
        conn.close()
    assert after_facts == before_facts, "改口径不动事实行"


# --- 口径版本：不在视图/行里，结果标签恒为当前版（单版无拆分）-----------------


def test_views_carry_no_caliber_version_and_labels_stay_current(retail_db: Path) -> None:
    """行级视图不带 caliber_version；版本标签在结果级，恒为目录当前版。

    计划 25 R3：只按最新版出数 —— M02 的当前版是 2.0.0（目录 versions
    的变更历史仍保留，仅供展示），行里/视图里不再有版本列。
    """
    conn = sqlite3.connect(retail_db)
    try:
        for view in sorted(CHATBI_VIEWS):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({view})")}
            assert "caliber_version" not in cols, view
    finally:
        conn.close()

    catalog = _catalog()
    assert catalog.get("M02").current_semver == "2.0.0"
    validated = validate_spec(
        QuerySpec(metric_ids=["M02"], period=FEB), _ctx(), catalog
    )
    assert dict(validated.metric_versions) == {"M02": "2.0.0"}


def test_version_label_has_no_split_at_the_change_point(retail_db: Path) -> None:
    """单版化：口径变更点（2026-02-01）两侧的版本标签不再一分为二。

    旧世界视图按行标 1.0.0/2.0.0 两版；现在查 2026-01 与查 2026-02
    的标签完全一致（都是当前版 2.0.0）——「按归属日期解析历史版本」的
    判定主体已消失，变更历史留在目录 versions 里。
    """
    catalog = _catalog()
    stamps = []
    for period in (
        {"start": "2026-01-01", "end": "2026-02-01", "tz": "Asia/Shanghai"},
        FEB,
    ):
        validated = validate_spec(
            QuerySpec(metric_ids=["M02"], period=period), _ctx(), catalog
        )
        stamps.append(dict(validated.metric_versions))
    assert stamps[0] == stamps[1] == {"M02": "2.0.0"}
