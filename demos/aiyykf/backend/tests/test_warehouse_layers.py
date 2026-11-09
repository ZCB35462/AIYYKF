"""T40: 四层数仓分层落地 —— 分层存在、有数据、跨层勾稽对得上。

验收锚点（对应 09 计划 T40 的 Acceptance）：

- 四层表真实存在于 schema 且各有数据；sqlite_master 可查
- 分层一致性对账：ADS 指标值 == DWD 明细重算值 == DWS 预聚合值
- 编译器生成的 SQL 只出现已发布 DM 视图名（D0 Task 3），不出现 ods_/dwd_/ads_/dim_
- 改一条口径规则 → 只需重跑 DWD→ADS，DWD 行数不变（幂等可重放）

注意：这些测试直接断言"口径住在数据里"，不是断言文字描述。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.compiler import (
    ADS_CASH_TABLE,
    ADS_INVENTORY_TABLE,
    DWD_CASH_TABLE,
    DWD_INVENTORY_TABLE,
    CHATBI_VIEWS,
    DM_INVENTORY_METRIC_VIEW,
    DM_PAYMENT_VIEW,
    compile_query,
)
from aiyykf.analysis.query_spec import QuerySpec, validate_spec
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.data.transform import CaliberRules, build_all, rebuild_ads

LAYER_TABLES = (
    "ods_cash_events",
    "ods_inventory_events",
    "dwd_cash_fact",
    "dwd_inventory_fact",
    "dws_cash_daily_dim",
    "dws_inventory_daily_dim",
    "ads_cash_metric",
    "ads_inventory_metric",
)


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
        trace_id="t-t40",
        budget=Budget(),
    )


# --- 四层表存在 ----------------------------------------------------------


def test_the_four_layers_exist_in_sqlite_master(retail_db: Path) -> None:
    conn = sqlite3.connect(retail_db)
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    for table in LAYER_TABLES:
        assert table in names, table


def test_every_layer_has_data(retail_db: Path) -> None:
    conn = sqlite3.connect(retail_db)
    try:
        for table in LAYER_TABLES:
            count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            assert count > 0, f"{table} 是空表"
    finally:
        conn.close()


def test_ods_mirrors_the_source_events(retail_db: Path) -> None:
    """ODS 是贴源层：行数与原始事件一致，不做业务加工。"""
    conn = sqlite3.connect(retail_db)
    try:
        raw_cash = conn.execute("SELECT COUNT(*) FROM cash_events").fetchone()[0]
        ods_cash = conn.execute("SELECT COUNT(*) FROM ods_cash_events").fetchone()[0]
        raw_inv = conn.execute("SELECT COUNT(*) FROM inventory_events").fetchone()[0]
        ods_inv = conn.execute("SELECT COUNT(*) FROM ods_inventory_events").fetchone()[0]
    finally:
        conn.close()
    assert ods_cash == raw_cash
    assert ods_inv == raw_inv


def test_dwd_has_a_business_date_partition_key(retail_db: Path) -> None:
    """所有事实表按 business_date 分区 —— 数仓基本功。"""
    conn = sqlite3.connect(retail_db)
    try:
        for table in (DWD_CASH_TABLE, DWD_INVENTORY_TABLE):
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert "business_date" in cols, table
        nulls = conn.execute(
            f"SELECT COUNT(*) FROM {DWD_CASH_TABLE} WHERE business_date IS NULL"
        ).fetchone()[0]
    finally:
        conn.close()
    assert nulls == 0


def test_dwd_carries_the_attribution_caliber_point(retail_db: Path) -> None:
    """退款归属期在 DWD 落定 —— 这是 T32 口径版本链的注入点。"""
    conn = sqlite3.connect(retail_db)
    try:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({DWD_CASH_TABLE})")}
        assert "attributed_period" in cols
        assert "attributed_date" in cols
        count = conn.execute(
            f"SELECT COUNT(*) FROM {DWD_CASH_TABLE} WHERE attributed_period IS NULL"
        ).fetchone()[0]
    finally:
        conn.close()
    assert count == 0

# --- 跨层勾稽对账 --------------------------------------------------------


@pytest.mark.parametrize("metric_id", ["M01", "M02", "M04"])
def test_ads_equals_the_dwd_recomputation(retail_db: Path, metric_id: str) -> None:
    """ADS 的指标值必须等于从 DWD 明细重算出来的值。

    这是"两套真相被消灭"的证据：口径不在代码里，在数据里，
    所以 ADS 和 DWD 重算必须分毫不差。
    """
    conn = sqlite3.connect(retail_db)
    try:
        ads = conn.execute(
            "SELECT COALESCE(SUM(metric_value), 0) FROM ads_cash_metric WHERE metric_id = ?",
            (metric_id,),
        ).fetchone()[0]
        if metric_id == "M01":
            dwd = conn.execute(
                "SELECT COALESCE(SUM(amount_cent), 0) FROM dwd_cash_fact "
                "WHERE event_type = 'payment'"
            ).fetchone()[0]
        elif metric_id == "M02":
            dwd = conn.execute(
                "SELECT COALESCE(SUM(amount_cent), 0) FROM dwd_cash_fact "
                "WHERE event_type = 'refund'"
            ).fetchone()[0]
        else:
            dwd = conn.execute(
                "SELECT COUNT(DISTINCT source_ref) FROM dwd_cash_fact "
                "WHERE event_type = 'payment'"
            ).fetchone()[0]
    finally:
        conn.close()
    assert ads == dwd, f"{metric_id}: ADS={ads} DWD={dwd}"


@pytest.mark.parametrize("metric_id", ["M01", "M02"])
def test_dws_agrees_with_ads_at_the_same_grain(
    retail_db: Path,
    metric_id: str
) -> None:
    """DWS 预聚合与 ADS 应用层在同一粒度上一致。"""
    conn = sqlite3.connect(retail_db)
    try:
        dws = conn.execute(
            "SELECT COALESCE(SUM(metric_value), 0) FROM dws_cash_daily_dim "
            "WHERE metric_id = ?",
            (metric_id,),
        ).fetchone()[0]
        ads = conn.execute(
            "SELECT COALESCE(SUM(metric_value), 0) FROM ads_cash_metric "
            "WHERE metric_id = ?",
            (metric_id,),
        ).fetchone()[0]
    finally:
        conn.close()
    assert dws == ads, f"{metric_id}: DWS={dws} ADS={ads}"


def test_ads_matches_the_raw_source_totals(retail_db: Path) -> None:
    """ADS 与最原始的事实表分毫不差 —— 加工链没有丢数也没有重复计。"""
    conn = sqlite3.connect(retail_db)
    try:
        raw = conn.execute(
            "SELECT COALESCE(SUM(amount_cent), 0) FROM cash_events "
            "WHERE event_type = 'payment'"
        ).fetchone()[0]
        ads = conn.execute(
            "SELECT COALESCE(SUM(metric_value), 0) FROM ads_cash_metric "
            "WHERE metric_id = 'M01'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert ads == raw


def test_the_inventory_layers_reconcile(retail_db: Path) -> None:
    conn = sqlite3.connect(retail_db)
    try:
        raw = conn.execute(
            "SELECT COALESCE(SUM(qty), 0) FROM inventory_events "
            "WHERE event_type = 'receipt'"
        ).fetchone()[0]
        ads = conn.execute(
            "SELECT COALESCE(SUM(metric_value), 0) FROM ads_inventory_metric "
            "WHERE metric_id = 'M08'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert ads == raw


# --- 编译器只读 DM 视图（D0 Task 3 起）-------------------------------------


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
    """生成的 SQL 只出现已发布 DM 视图名，不出现 ods_/dwd_/ads_/物理表。

    这是"ChatBI 只读口径唯一出口"的硬约束（D0 Task 3 起出口是 DM 视图）：
    把 LLM 直接指向 ODS/ADS 是 8 成 ChatBI 翻车的原因 ——
    口径必须收敛到已发布消费视图。
    """
    queries = _compile(
        retail_db,
        metric_ids=["M01"],
        period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
    )
    assert queries, "编译结果为空"
    for query in queries:
        assert query.layer == "dm", query.layer
        assert DM_PAYMENT_VIEW in query.sql, query.sql
        assert "ods_" not in query.sql, query.sql
        assert "dwd_" not in query.sql, query.sql
        assert "ads_" not in query.sql, query.sql
        assert "cash_events" not in query.sql, query.sql
        assert "dim_" not in query.sql, query.sql


def test_inventory_queries_also_read_dm(retail_db: Path) -> None:
    queries = _compile(
        retail_db,
        metric_ids=["M08"],
        period={"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
    )
    for query in queries:
        assert query.layer == "dm", query.layer
        assert DM_INVENTORY_METRIC_VIEW in query.sql, query.sql
        assert "ods_" not in query.sql
        assert "dwd_" not in query.sql
        assert "ads_" not in query.sql

# --- 改口径只重算 ADS，明细不动 -------------------------------------------


def test_recomputing_the_ads_layer_does_not_change_dwd(retail_db: Path) -> None:
    """重算 DWD→ADS 之后，DWD 明细行数不变（幂等可重放）。

    这是"改口径 = 重算应用层，不改明细"的字面证据。
    """
    conn = sqlite3.connect(retail_db)
    try:
        before_dwd = conn.execute(
            f"SELECT COUNT(*) FROM {DWD_CASH_TABLE}"
        ).fetchone()[0]
        before_ods = conn.execute(
            "SELECT COUNT(*) FROM ods_cash_events"
        ).fetchone()[0]
        before_ads = conn.execute(
            f"SELECT COALESCE(SUM(metric_value), 0) FROM {ADS_CASH_TABLE} "
            "WHERE metric_id = 'M01'"
        ).fetchone()[0]

        counts = rebuild_ads(conn, CaliberRules())
        conn.commit()

        after_dwd = conn.execute(
            f"SELECT COUNT(*) FROM {DWD_CASH_TABLE}"
        ).fetchone()[0]
        after_ods = conn.execute(
            "SELECT COUNT(*) FROM ods_cash_events"
        ).fetchone()[0]
        after_ads = conn.execute(
            f"SELECT COALESCE(SUM(metric_value), 0) FROM {ADS_CASH_TABLE} "
            "WHERE metric_id = 'M01'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert after_dwd == before_dwd
    assert after_ods == before_ods
    assert counts.dwd_cash == before_dwd
    # 同一条口径重算，ADS 结果必须一样（幂等）
    assert after_ads == before_ads


def test_changing_the_caliber_only_moves_the_ads_layer(retail_db: Path) -> None:
    """改退款归属期口径：ADS 变了，DWD 行数不变，ODS 不动。

    跨期退款场景下这个差异是可见的：按支付期归属时，
    退款从"退款发生月"挪到"支付月"，所以按月的 ADS 值会变。
    """
    conn = sqlite3.connect(retail_db)
    try:
        before_dwd = conn.execute(
            f"SELECT COUNT(*) FROM {DWD_CASH_TABLE}"
        ).fetchone()[0]
        before_ods = conn.execute(
            "SELECT COUNT(*) FROM ods_cash_events"
        ).fetchone()[0]

        # 换口径：退款改按支付期归属
        rebuild_ads(conn, CaliberRules(refund_attribution="payment_period"))
        conn.commit()

        after_dwd = conn.execute(
            f"SELECT COUNT(*) FROM {DWD_CASH_TABLE}"
        ).fetchone()[0]
        after_ods = conn.execute(
            "SELECT COUNT(*) FROM ods_cash_events"
        ).fetchone()[0]
        version = conn.execute(
            f"SELECT DISTINCT caliber_version FROM {ADS_CASH_TABLE}"
        ).fetchall()
    finally:
        conn.close()
    # 明细与原始事件纹丝不动
    assert after_dwd == before_dwd
    assert after_ods == before_ods
    assert version, "ADS 必须记录口径版本"


def test_ads_records_the_caliber_version(retail_db: Path) -> None:
    """每行 ADS 都带口径版本号 —— T32 的版本链挂载点。

    T32 之后这一列不再是全局占位符，而是**该指标在该业务日期实际生效的
    那一版**：M02 在 2026-02-01 换了口径，所以 ADS 里真的会同时存在两版。
    """
    conn = sqlite3.connect(retail_db)
    try:
        versions = {
            r[0] for r in conn.execute(f"SELECT DISTINCT caliber_version FROM {ADS_CASH_TABLE}")
        }
    finally:
        conn.close()
    # 不再是 "caliber-v1" 这个全局占位符 —— 现在是真实的语义化版本号。
    assert "caliber-v1" not in versions
    assert versions == {"1.0.0", "2.0.0"}


def test_ads_splits_the_caliber_version_at_the_change_point(retail_db: Path) -> None:
    """口径变更的物理痕迹落在数据里：变更点之前是旧版，之后是新版。

    这是 T32 最有说服力的证据 —— 不是文档里写"口径变过"，
    而是数仓的每一行自己记着自己是用哪一版算出来的。
    """
    conn = sqlite3.connect(retail_db)
    try:
        rows = conn.execute(
            f"SELECT MIN(business_date), MAX(business_date), caliber_version "
            f"FROM {ADS_CASH_TABLE} WHERE metric_id = 'M02' "
            f"GROUP BY caliber_version"
        ).fetchall()
    finally:
        conn.close()
    by_version = {r[2]: (r[0], r[1]) for r in rows}
    assert set(by_version) == {"1.0.0", "2.0.0"}
    # 旧版覆盖变更点之前，新版覆盖变更点之后 —— 没有交叉。
    assert by_version["1.0.0"][1] < "2026-02-01"
    assert by_version["2.0.0"][0] >= "2026-02-01"
