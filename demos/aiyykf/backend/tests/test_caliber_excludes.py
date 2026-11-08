"""T32/T34：结构化 excludes —— 排除项必须真的改变数字。

**「口径卡写了排除测试订单」不等于「测试订单被排除了」。**

这条测试盯的就是这两者的差别：

1. 目录里的 excludes 是**说明性文本** —— 编译不成 SQL；
2. 目录里的 excludes_rules 是**结构化条款** —— 能落到 WHERE 上；
3. 排除发生在 **ADS 层**（口径的唯一出口），不是查询层；
4. **重算后数字变了** —— 这才叫口径生效。

基准：`retail-excludes-v1` = 演示故事 + 500,000 分测试订单。
手算常量见 `oracles/caliber_drift.py` 的说明（不 import 被测代码）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.data.transform import CaliberRules, rebuild_ads

# --- 手算常量（retail-excludes-v1 = retail-demo-v1 + 测试订单）-----------
#
# 测试订单：2026-01 三单 100,000 分 = 300,000；2026-02 两单 100,000 分 = 200,000。
# 合计 500,000 分。
TEST_JAN_CENTS = 300_000
TEST_FEB_CENTS = 200_000
TEST_TOTAL_CENTS = 500_000

# 演示故事的原始支付总额（与 retail-demo-v1 相同）。
RAW_JAN_PAYMENT_CENTS = 11_800_000
RAW_FEB_PAYMENT_CENTS = 10_200_000

# 排除测试订单之后应得的支付总额。
CALIBER_JAN_PAYMENT_CENTS = RAW_JAN_PAYMENT_CENTS - TEST_JAN_CENTS
CALIBER_FEB_PAYMENT_CENTS = RAW_FEB_PAYMENT_CENTS - TEST_FEB_CENTS


@pytest.fixture
def excludes_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(
            template_version="retail-excludes-v1", seed=42, schema_version="v1"
        ),
        tmp_path,
    )
    return manifest.database_path


def _ads_total(db: Path, metric_id: str) -> int:
    conn = sqlite3.connect(db)
    try:
        return int(
            conn.execute(
                "SELECT COALESCE(SUM(metric_value), 0) FROM ads_cash_metric "
                "WHERE metric_id = ?",
                (metric_id,),
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _raw_payment_total(db: Path) -> int:
    conn = sqlite3.connect(db)
    try:
        return int(
            conn.execute(
                "SELECT COALESCE(SUM(amount_cent), 0) FROM cash_events "
                "WHERE event_type = 'payment'"
            ).fetchone()[0]
        )
    finally:
        conn.close()


def test_the_catalog_declares_structured_exclusions() -> None:
    """**排除项必须是结构化的** —— 文本没法编译成 SQL。"""
    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.core.assets import catalog_path

    catalog = load_catalog(catalog_path())
    for mid in ("M01", "M02", "M04"):
        rules = catalog.metrics[mid].excludes_rules
        assert rules, f"{mid} 缺结构化排除项"
        assert "test-" in rules.get("exclude_source_prefixes", ()), mid


def test_the_text_excludes_and_the_structured_rules_both_exist() -> None:
    """**说明性文本与可执行条款要同时在** —— 一个给人看，一个给机器执行。"""
    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.core.assets import catalog_path

    catalog = load_catalog(catalog_path())
    for mid in ("M01", "M02", "M04"):
        card = catalog.metrics[mid].caliber
        assert card is not None
        assert card.excludes, f"{mid} 缺说明性 excludes"
        assert catalog.metrics[mid].excludes_rules, f"{mid} 缺结构化 excludes_rules"


def test_the_test_orders_are_present_in_the_raw_events(excludes_db: Path) -> None:
    """**先要有可排除的行** —— 没有就无从证明排除生效。"""
    conn = sqlite3.connect(excludes_db)
    try:
        n, total = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(amount_cent), 0) FROM cash_events "
            "WHERE source_ref LIKE 'test-%'"
        ).fetchone()
    finally:
        conn.close()
    assert n == 5
    assert total == TEST_TOTAL_CENTS


def test_the_exclusion_changes_the_ads_number(excludes_db: Path) -> None:
    """**排除项真的把数改了** —— 这才是"口径生效"。"""
    raw = _raw_payment_total(excludes_db)
    assert raw == RAW_JAN_PAYMENT_CENTS + RAW_FEB_PAYMENT_CENTS

    ads = _ads_total(excludes_db, "M01")
    assert ads == raw - TEST_TOTAL_CENTS
    assert ads == CALIBER_JAN_PAYMENT_CENTS + CALIBER_FEB_PAYMENT_CENTS


def test_the_exclusion_is_per_month(excludes_db: Path) -> None:
    """**排除是逐行的**，不是把总数减掉一个常数。"""
    conn = sqlite3.connect(excludes_db)
    try:
        rows = conn.execute(
            "SELECT substr(business_date, 1, 7), COALESCE(SUM(metric_value), 0) "
            "FROM ads_cash_metric WHERE metric_id = 'M01' GROUP BY 1 ORDER BY 1"
        ).fetchall()
    finally:
        conn.close()
    got = {str(r[0]): int(r[1]) for r in rows}
    assert got["2026-01"] == CALIBER_JAN_PAYMENT_CENTS
    assert got["2026-02"] == CALIBER_FEB_PAYMENT_CENTS


def test_the_order_count_is_excluded_too(excludes_db: Path) -> None:
    """**M04（订单数）也按同一套规则排除** —— 口径对所有指标一致。"""
    conn = sqlite3.connect(excludes_db)
    try:
        raw_orders = conn.execute(
            "SELECT COUNT(DISTINCT source_ref) FROM cash_events "
            "WHERE event_type = 'payment'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert _ads_total(excludes_db, "M04") == raw_orders - 5


def test_the_dws_layer_applies_the_same_exclusion(excludes_db: Path) -> None:
    """**DWS 与 ADS 必须对得上** —— 只在 ADS 排除的话这条不变量就废了。"""
    conn = sqlite3.connect(excludes_db)
    try:
        dws = conn.execute(
            "SELECT COALESCE(SUM(metric_value), 0) FROM dws_cash_daily_dim "
            "WHERE metric_id = 'M01'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert dws == _ads_total(excludes_db, "M01")


def test_rebuilding_without_the_exclusion_restores_the_raw_number(
    excludes_db: Path,
) -> None:
    """**把排除规则摘掉，数字就回到全量** —— 证明数是被规则改的，不是碰巧。

    这条是「排除生效」最硬的证据：同一个数据集，
    同一套代码，**只改规则不改数据**，两个数对得上。
    """
    before = _ads_total(excludes_db, "M01")
    assert before == CALIBER_JAN_PAYMENT_CENTS + CALIBER_FEB_PAYMENT_CENTS

    conn = sqlite3.connect(excludes_db)
    try:
        # 空规则 = 不排除任何东西 —— 数据一行没动。
        rebuild_ads(conn, CaliberRules())
        conn.commit()
        after = conn.execute(
            "SELECT COALESCE(SUM(metric_value), 0) FROM ads_cash_metric "
            "WHERE metric_id = 'M01'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert after == RAW_JAN_PAYMENT_CENTS + RAW_FEB_PAYMENT_CENTS
    assert after == before + TEST_TOTAL_CENTS


def test_the_demo_fixture_has_no_test_orders(excludes_db: Path) -> None:
    """**演示数据集本身不含测试订单** —— 排除规则对它是空操作。

    这条很重要：演示数字（11,500,000 / 10,000,000）不能因为
    加了排除规则而变 —— 变的应该是**带测试单的专门数据集**。
    """
    from aiyykf.data.generator import GeneratorConfig, generate as _generate

    tmp = excludes_db.parent / "demo"
    demo = _generate(
        GeneratorConfig(
            template_version="retail-demo-v1", seed=42, schema_version="v1"
        ),
        tmp,
    )
    conn = sqlite3.connect(demo.database_path)
    try:
        n = conn.execute(
            "SELECT COUNT(*) FROM cash_events WHERE source_ref LIKE 'test-%'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert n == 0
