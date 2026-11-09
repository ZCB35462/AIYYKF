"""M0-C01 oracle：跨期退款 × 口径版本 × 归属期（Review Focus #1）。

**规则：期望值 = 手算常量 + 测试侧对 cash_events 原始事件的直接 SQL，
不 import transform / compiler 的公式算期望。**

import 被测公式算期望 = 拿被测代码验被测代码；这里每一个数字都来自
下面的场景手算表，并由测试侧 SQL 对原始事件独立复核。

场景（generate 后在**隔离副本**上改写 cash_events 并重跑加工，
不动任何活动库）：

    支付 100 元 = 10000 分 @ 2026-01-31T10:00:00（source_ref ord-m0c01）
    退款  10 元 =  1000 分 @ 2026-01-31T11:00:00（同月退款，source_ref ord-m0c01）
    退款  20 元 =  2000 分 @ 2026-02-02T09:00:00（**跨月退款**，source_ref ord-m0c01）

两套口径归属规则（metrics-v1.yaml M02/M03 的版本语义）：

* v1（semver 1.0.0，2026-01-31 及以前生效）：退款按**原支付期**归属
  （CaliberRules(refund_attribution="payment_period")）
* v2（semver 2.0.0，2026-02-01 起生效）：退款按**退款发生期**归属
  （CaliberRules(refund_attribution="own_period")）

版本标签的判定基准是**指标 × 业务归属日期**（金额落在哪一天，就用
该指标那一天生效的口径版本）——不是事件发生日、不是查询起点：

* v1 下跨月退款落在 2026-01-31（支付日）→ 标 1.0.0；
* v2 下跨月退款落在 2026-02-02（退款日）→ 标 2.0.0。
* M01/M04 无口径变更，任何日期都标 1.0.0（其唯一版本）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.query_spec import QuerySpec, validate_spec
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.data.transform import CaliberRules, build_all, caliber_rules_from_catalog

# --- 手算期望表（分）----------------------------------------------------
#
# 出处：上面的场景描述，逐笔手算，不经过任何被测代码。
# 支付 10000；退款 1000（同月）+ 2000（跨月）= 3000。

# v1（退款按原支付期归属）：两笔退款都落到支付月 2026-01。
V1_MONTHLY = {
    "2026-01": {"payment": 10_000, "refund": 3_000, "net": 7_000},
    "2026-02": {"payment": 0, "refund": 0, "net": 0},
}
# v2（退款按退款发生期归属）：跨月退款留在退款月 2026-02。
V2_MONTHLY = {
    "2026-01": {"payment": 10_000, "refund": 1_000, "net": 9_000},
    "2026-02": {"payment": 0, "refund": 2_000, "net": -2_000},
}
MONTHS = ("2026-01", "2026-02")

# 口径版本标签按 **指标 × 业务归属日期** 解析 metrics-v1.yaml 的版本链：
#   M02：1.0.0 = 1970-01-01 ~ 2026-01-31（含端点）；2.0.0 = 2026-02-01 ~ 至今
#   M01/M04：无口径变更（旧 YAML 自动包装为单版本 1.0.0），任何日期都标 1.0.0
LABEL_BY_METRIC_DATE = {
    ("M01", "2026-01-31"): "1.0.0",
    ("M01", "2026-02-02"): "1.0.0",
    ("M02", "2026-01-31"): "1.0.0",
    ("M02", "2026-02-02"): "2.0.0",
    ("M04", "2026-01-31"): "1.0.0",
    ("M04", "2026-02-02"): "1.0.0",
}

# 场景事件（event_id, event_type, amount_cent, occurred_at, source_ref）
SCENARIO_EVENTS = (
    ("m0-pay", "payment", 10_000, "2026-01-31T10:00:00", "ord-m0c01"),
    ("m0-rf1", "refund", 1_000, "2026-01-31T11:00:00", "ord-m0c01"),
    ("m0-rf2", "refund", 2_000, "2026-02-02T09:00:00", "ord-m0c01"),
)

# 业务日期（归属基准的手算表）：
#   v1：m0-rf2 的业务归属日期 = 原支付日 2026-01-31（跨月退款被拉回支付月）
#   v2：m0-rf2 的业务归属日期 = 退款发生日 2026-02-02
V1_REFUND_BUSINESS_DATES = {"m0-rf1": "2026-01-31", "m0-rf2": "2026-01-31"}
V2_REFUND_BUSINESS_DATES = {"m0-rf1": "2026-01-31", "m0-rf2": "2026-02-02"}


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-m0-c01",
        budget=Budget(),
    )


# --- fixture：生成 → 隔离副本 → 改写事件 --------------------------------


def _copy_db(src: Path, dst: Path) -> None:
    with sqlite3.connect(src) as s, sqlite3.connect(dst) as d:
        s.backup(d)


@pytest.fixture(scope="module")
def scenario_db(tmp_path_factory) -> Path:
    """generate(retail-demo-v1) 后在隔离副本上改写事件。

    活动库/生成库都不动：改写和重跑加工全部发生在副本文件上。
    """
    tmp = tmp_path_factory.mktemp("m0-c01-oracle")
    manifest = generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp,
    )
    isolated = tmp / "oracle-copy.sqlite"
    _copy_db(manifest.database_path, isolated)

    with sqlite3.connect(isolated) as conn:
        conn.execute("DELETE FROM cash_events")
        conn.executemany(
            "INSERT INTO cash_events(event_id, event_type, amount_cent, occurred_at, "
            "source_ref, region_code, channel, branch_code, store_code, sku_code) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                (eid, etype, amount, occurred, ref, "CN-ALL", "all", "ALL", "ALL", "ALL")
                for eid, etype, amount, occurred, ref in SCENARIO_EVENTS
            ],
        )
        conn.commit()
    return isolated


def _rules(attribution: str) -> CaliberRules:
    """按指定口径归属规则构建规则集（版本链仍取自指标目录）。

    v1 口径 = payment_period；v2 口径 = own_period。
    """
    base = caliber_rules_from_catalog()
    return CaliberRules(
        refund_attribution=attribution,
        version_by_metric_date=base.version_by_metric_date,
        version_chain=base.version_chain,
        excludes_rules=base.excludes_rules,
    )


def _build(db: Path, attribution: str) -> None:
    """在副本上重跑完整加工链（ODS→DWD→DWS→ADS）。"""
    with sqlite3.connect(db) as conn:
        build_all(conn, _rules(attribution))
        conn.commit()


# --- 测试侧独立 SQL：只查 cash_events 原始事件 --------------------------


def _raw_monthly(db: Path, attribution: str) -> dict[str, dict[str, int]]:
    """测试侧 SQL：按月的支付/退款（分），不借任何被测公式。

    payment_period：退款 JOIN 同 source_ref 的支付取支付月；
    own_period：退款按自身发生月。净额 = 支付 − 退款（手算）。
    """
    conn = sqlite3.connect(db)
    try:
        rows: dict[str, dict[str, int]] = {
            m: {"payment": 0, "refund": 0} for m in MONTHS
        }
        for ym, total in conn.execute(
            "SELECT substr(occurred_at, 1, 7), COALESCE(SUM(amount_cent), 0) "
            "FROM cash_events WHERE event_type = 'payment' GROUP BY 1"
        ):
            rows.setdefault(str(ym), {"payment": 0, "refund": 0})["payment"] = int(total)
        if attribution == "payment_period":
            refund_sql = (
                "SELECT substr(p.occurred_at, 1, 7), COALESCE(SUM(d.amount_cent), 0) "
                "FROM cash_events d JOIN cash_events p "
                "  ON p.source_ref = d.source_ref AND p.event_type = 'payment' "
                "WHERE d.event_type = 'refund' GROUP BY 1"
            )
        else:
            refund_sql = (
                "SELECT substr(occurred_at, 1, 7), COALESCE(SUM(amount_cent), 0) "
                "FROM cash_events WHERE event_type = 'refund' GROUP BY 1"
            )
        for ym, total in conn.execute(refund_sql):
            rows.setdefault(str(ym), {"payment": 0, "refund": 0})["refund"] = int(total)
    finally:
        conn.close()
    for entry in rows.values():
        entry["net"] = entry["payment"] - entry["refund"]
    return rows


# --- SUT 侧读数（ADS / DM）---------------------------------------------


def _ads_monthly(db: Path) -> dict[str, dict[str, int]]:
    conn = sqlite3.connect(db)
    try:
        rows = {m: {"payment": 0, "refund": 0} for m in MONTHS}
        for ym, mid, total in conn.execute(
            "SELECT substr(business_date, 1, 7), metric_id, COALESCE(SUM(metric_value), 0) "
            "FROM ads_cash_metric WHERE metric_id IN ('M01', 'M02') GROUP BY 1, 2"
        ):
            rows.setdefault(str(ym), {"payment": 0, "refund": 0})[
                "payment" if mid == "M01" else "refund"
            ] = int(total)
    finally:
        conn.close()
    for entry in rows.values():
        entry["net"] = entry["payment"] - entry["refund"]
    return rows


def _ads_rows(db: Path) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute(
            "SELECT business_date, metric_id, metric_value, event_count, caliber_version "
            "FROM ads_cash_metric ORDER BY business_date, metric_id"
        ).fetchall()
    finally:
        conn.close()


_CASH_COLS = (
    "business_date, region_code, channel, branch_code, store_code, sku_code, "
    "metric_id, metric_value, event_count, caliber_version"
)


def _dm_vs_ads(db: Path, view: str, metric_ids: tuple[str, ...]) -> None:
    conn = sqlite3.connect(db)
    try:
        view_rows = sorted(conn.execute(f"SELECT {_CASH_COLS} FROM {view}").fetchall())
        placeholders = ", ".join("?" for _ in metric_ids)
        ads_rows = sorted(
            conn.execute(
                f"SELECT {_CASH_COLS} FROM ads_cash_metric WHERE metric_id IN ({placeholders})",
                metric_ids,
            ).fetchall()
        )
    finally:
        conn.close()
    assert view_rows == ads_rows, f"{view} 与 ads_cash_metric 行级不一致"


# ---------------------------------------------------------------------------
# 0. oracle 自检：手算表 == 测试侧 SQL 对原始事件的独立核数
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("attribution", "expected"),
    [("payment_period", V1_MONTHLY), ("own_period", V2_MONTHLY)],
)
def test_the_hand_table_matches_the_raw_event_sql(
    scenario_db: Path, attribution: str, expected: dict
) -> None:
    """手算表必须与独立 SQL 一致 —— oracle 自己先不能错。"""
    assert _raw_monthly(scenario_db, attribution) == expected


# ---------------------------------------------------------------------------
# 1. v1（退款按原支付期归属）：金额、月份、净额
# ---------------------------------------------------------------------------


def test_v1_payment_period_monthly_amounts_and_net(scenario_db: Path) -> None:
    """逐月核数：跨月退款被拉回支付月，2026-02 的退款为 0。"""
    _build(scenario_db, "payment_period")
    assert _ads_monthly(scenario_db) == V1_MONTHLY


def test_v1_moves_the_cross_month_refund_to_the_payment_date(scenario_db: Path) -> None:
    """业务归属日期：跨月退款落在 2026-01-31（支付日），不落在 2026-02-02。"""
    _build(scenario_db, "payment_period")
    by_date = {}
    for business_date, _mid, value, _cnt, _ver in _ads_rows(scenario_db):
        if _mid == "M02":
            by_date[business_date] = by_date.get(business_date, 0) + value
    assert by_date == {"2026-01-31": 3_000}


# ---------------------------------------------------------------------------
# 2. v1：版本标签按业务归属日期（不是事件发生日）
# ---------------------------------------------------------------------------


def test_v1_stamps_the_version_of_the_attributed_date(scenario_db: Path) -> None:
    """跨月退款发生于 2026-02-02（2.0.0 时代），但按 v1 归属到 2026-01-31，
    标签必须是归属日生效的 1.0.0 —— 标签与实际算法同基准。"""
    _build(scenario_db, "payment_period")
    rows = _ads_rows(scenario_db)
    assert rows, "ADS 不应为空"
    for business_date, mid, _val, _cnt, version in rows:
        assert version == LABEL_BY_METRIC_DATE[(mid, business_date[:10])], (
            f"{mid}@{business_date} 的口径版本标签应按指标×业务归属日期解析"
        )
    versions = {r[4] for r in rows}
    assert versions == {"1.0.0"}


# ---------------------------------------------------------------------------
# 3. v2（退款按退款发生期归属）：金额、月份、净额
# ---------------------------------------------------------------------------


def test_v2_own_period_monthly_amounts_and_net(scenario_db: Path) -> None:
    """逐月核数：跨月退款留在退款月 2026-02。"""
    _build(scenario_db, "own_period")
    assert _ads_monthly(scenario_db) == V2_MONTHLY


def test_v2_keeps_the_cross_month_refund_on_the_refund_date(scenario_db: Path) -> None:
    _build(scenario_db, "own_period")
    by_date = {}
    for business_date, mid, value, _cnt, _ver in _ads_rows(scenario_db):
        if mid == "M02":
            by_date[business_date] = by_date.get(business_date, 0) + value
    assert by_date == {"2026-01-31": 1_000, "2026-02-02": 2_000}


# ---------------------------------------------------------------------------
# 4. v2：版本标签在变更点 2026-02-01 一分为二
# ---------------------------------------------------------------------------


def test_v2_stamps_versions_split_at_the_change_point(scenario_db: Path) -> None:
    _build(scenario_db, "own_period")
    rows = _ads_rows(scenario_db)
    assert rows, "ADS 不应为空"
    for business_date, mid, _val, _cnt, version in rows:
        assert version == LABEL_BY_METRIC_DATE[(mid, business_date[:10])]
    versions = {r[4] for r in rows}
    assert versions == {"1.0.0", "2.0.0"}


# ---------------------------------------------------------------------------
# 5. ADS 与 DM 视图行级一致（两套口径都查）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("attribution", ["payment_period", "own_period"])
def test_ads_and_the_dm_views_agree_row_by_row(
    scenario_db: Path, attribution: str
) -> None:
    """dm_payment_daily / dm_refund_daily 是 ADS 的只读投影：
    metric_value / event_count / caliber_version 逐行一致。"""
    _build(scenario_db, attribution)
    _dm_vs_ads(scenario_db, "dm_payment_daily", ("M01", "M04"))
    _dm_vs_ads(scenario_db, "dm_refund_daily", ("M02",))


# ---------------------------------------------------------------------------
# 6. 结果版本标签与行级 caliber_version 同基准
# ---------------------------------------------------------------------------


def test_result_version_labels_match_the_row_labels(scenario_db: Path) -> None:
    """查询结果的口径版本标签（ValidatedSpec.metric_versions）与
    同期 ADS 行上的 caliber_version 同基准 —— 同一 metric_id×业务日期
    只有一个版本真相。"""
    _build(scenario_db, "own_period")
    conn = sqlite3.connect(scenario_db)
    try:
        for month, end, expected in (
            ("2026-01", "2026-02-01", "1.0.0"),
            ("2026-02", "2026-03-01", "2.0.0"),
        ):
            row_labels = {
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT caliber_version FROM ads_cash_metric "
                    "WHERE metric_id = 'M02' AND substr(business_date, 1, 7) = ?",
                    (month,),
                )
            }
            assert row_labels == {expected}, f"{month} 行级标签应为 {expected}，实为 {row_labels}"
            spec = QuerySpec(
                metric_ids=["M02"],
                period={"start": f"{month}-01", "end": end, "tz": "Asia/Shanghai"},
            )
            validated = validate_spec(spec, _ctx())
            assert dict(validated.metric_versions) == {"M02": expected}
    finally:
        conn.close()
