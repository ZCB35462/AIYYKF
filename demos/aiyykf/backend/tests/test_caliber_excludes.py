"""T32/T34：结构化 excludes —— 排除项必须真的改变数字。

**「口径卡写了排除测试订单」不等于「测试订单被排除了」。**

这条测试盯的就是这两者的差别：

1. 目录里的 excludes 是**说明性文本** —— 编译不成 SQL；
2. 目录里的 excludes_rules 是**结构化条款** —— 能落到 WHERE 上；
3. 排除发生在**查询时聚合**（口径的可执行形态渲染进 WHERE），不是查询后改数；
4. **重算后数字变了** —— 这才叫口径生效。

基准：`retail-excludes-v1` = 演示故事 + 500,000 分测试订单。
手算常量见 `oracles/caliber_drift.py` 的说明（不 import 被测代码）。
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from aiyykf.analysis.executor import query_metrics
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate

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

PERIOD_ALL = {"start": "2026-01-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}
PERIOD_BY_MONTH = {
    "2026-01": {"start": "2026-01-01", "end": "2026-02-01", "tz": "Asia/Shanghai"},
    "2026-02": {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
}


@pytest.fixture
def excludes_db(tmp_path: Path) -> Path:
    manifest = generate(
        GeneratorConfig(
            template_version="retail-excludes-v1", seed=42, schema_version="v1"
        ),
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
        release_id="rel-excl",
        trace_id="t-excl",
        budget=Budget(),
    )


def _catalog():
    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.core.assets import catalog_path

    return load_catalog(catalog_path())


def _served_total(
    db: Path,
    metric_id: str,
    *,
    period: dict | None = None,
    catalog=None,
) -> int:
    """受控查询出的指标值 —— 查询时聚合（含目录渲染的结构化排除）。"""
    result = query_metrics(
        {"metric_ids": [metric_id], "period": period or PERIOD_ALL},
        _ctx(),
        database_path=db,
        dataset_id="retail-excludes-v1",
        catalog=catalog if catalog is not None else _catalog(),
    )
    return int(result.totals[metric_id])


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

    ads = _served_total(excludes_db, "M01")
    assert ads == raw - TEST_TOTAL_CENTS
    assert ads == CALIBER_JAN_PAYMENT_CENTS + CALIBER_FEB_PAYMENT_CENTS
    # 评测硬锚：retail-excludes-v1 全期 M01 = 22,000,000 − 500,000
    assert ads == 21_500_000


def test_the_exclusion_is_per_month(excludes_db: Path) -> None:
    """**排除是逐行的**，不是把总数减掉一个常数。"""
    got = {
        month: _served_total(excludes_db, "M01", period=period)
        for month, period in PERIOD_BY_MONTH.items()
    }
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
    assert _served_total(excludes_db, "M04") == raw_orders - 5


def test_removing_the_exclusion_restores_the_raw_number(
    excludes_db: Path,
) -> None:
    """**把排除规则摘掉，数字就回到全量** —— 证明数是被规则改的，不是碰巧。

    这条是「排除生效」最硬的证据：同一个数据集，
    同一套代码，**只改目录的 excludes_rules 不改数据**，两个数对得上，而且即时生效。
    """
    before = _served_total(excludes_db, "M01")
    assert before == CALIBER_JAN_PAYMENT_CENTS + CALIBER_FEB_PAYMENT_CENTS

    # 空规则 = 不排除任何东西 —— 数据一行没动，查询时聚合立刻恢复全量。
    catalog = _catalog()
    stripped = replace(
        catalog,
        metrics={
            **catalog.metrics,
            "M01": replace(catalog.metrics["M01"], excludes_rules={}),
        },
    )
    after = _served_total(excludes_db, "M01", catalog=stripped)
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
