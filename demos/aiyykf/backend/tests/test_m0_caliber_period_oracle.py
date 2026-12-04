"""M0-C01 oracle：跨期退款 × 口径版本 × 归属期（Review Focus #1）。

**规则：期望值 = 手算常量 + 测试侧对 cash_events 原始事件的直接 SQL，
不 import transform / compiler 的公式算期望。**

import 被测公式算期望 = 拿被测代码验被测代码；这里每一个数字都来自
下面的场景手算表，并由测试侧 SQL 对原始事件独立复核。

场景（generate 后在**隔离副本**上改写 cash_events，不动任何活动库）：

    支付 100 元 = 10000 分 @ 2026-01-31T10:00:00（source_ref ord-m0c01）
    退款  10 元 =  1000 分 @ 2026-01-31T11:00:00（同月退款，source_ref ord-m0c01）
    退款  20 元 =  2000 分 @ 2026-02-02T09:00:00（**跨月退款**，source_ref ord-m0c01）

口径单版化（计划 25 R3）：查询路径只按**当前版**口径出数 ——
M02 当前版 2.0.0（退款按退款发生期归属）。历史 v1（退款按原支付期归属）
只留在目录 versions 变更历史里，不再参与出数、不再按归属日期解析历史版本。

两时代版本并存的判定主体已消失，本文件改写为单版语义：

* 任意期间的版本标签都是当前版（ValidatedSpec.metric_versions）；
* 跨期对比直接给差值，不再触发跨期漂移拦截（无 DriftWarning）；
* 历史 v1 手算表（V1_MONTHLY）保留为变更历史的期望值，由 oracle 自检
  对原始事件独立复核 —— 但它不再是查询路径的出数结果。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from aiyykf.analysis.executor import query_metrics
from aiyykf.analysis.query_spec import QuerySpec, validate_spec
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate

# --- 手算期望表（分）----------------------------------------------------
#
# 出处：上面的场景描述，逐笔手算，不经过任何被测代码。
# 支付 10000；退款 1000（同月）+ 2000（跨月）= 3000。

# v1（退款按原支付期归属）：两笔退款都落到支付月 2026-01。
# 历史口径的手算表（目录 versions 变更历史的期望值）—— 不再出数。
V1_MONTHLY = {
    "2026-01": {"payment": 10_000, "refund": 3_000, "net": 7_000},
    "2026-02": {"payment": 0, "refund": 0, "net": 0},
}
# v2（退款按退款发生期归属）：跨月退款留在退款月 2026-02。
# 当前版（M02=2.0.0）唯一出数口径。
V2_MONTHLY = {
    "2026-01": {"payment": 10_000, "refund": 1_000, "net": 9_000},
    "2026-02": {"payment": 0, "refund": 2_000, "net": -2_000},
}
MONTHS = ("2026-01", "2026-02")

# 目录 versions = 变更历史 + current_semver（计划 25 R3）：
#   M02：1.0.0 = 1970-01-01 ~ 2026-01-31（含端点）；2.0.0 = 2026-02-01 ~ 至今
#   M01/M04：无口径变更（旧 YAML 自动包装为单版本 1.0.0）
# 任意期间出数都用 current_semver —— 下表是单版化后的期望标签。
CURRENT_VERSION_BY_METRIC = {
    "M01": "1.0.0",
    "M02": "2.0.0",
    "M03": "2.0.0",
    "M04": "1.0.0",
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

    活动库/生成库都不动：改写全部发生在副本文件上。
    查询时聚合 —— 改写即生效，没有预加工可重跑。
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


# --- 测试侧独立 SQL：只查 cash_events 原始事件 --------------------------


def _raw_monthly(db: Path, attribution: str) -> dict[str, dict[str, int]]:
    """测试侧 SQL：按月的支付/退款（分），不借任何被测公式。

    payment_period：退款 JOIN 同 source_ref 的支付取支付月（历史 v1 语义）；
    own_period：退款按自身发生月（当前版 v2 语义）。净额 = 支付 − 退款（手算）。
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


# --- SUT 侧读数（受控查询：validate → 编译 → 查询时聚合 → 只读执行）----


def _query_period(
    db: Path, start: str, end: str, metric_ids=("M01", "M02", "M03")
):
    return query_metrics(
        QuerySpec(
            metric_ids=list(metric_ids),
            period={"start": start, "end": end, "tz": "Asia/Shanghai"},
        ),
        _ctx(),
        database_path=db,
        dataset_id="m0-c01-oracle",
    )


def _query_month(db: Path, month: str):
    end = {"2026-01": "2026-02-01", "2026-02": "2026-03-01"}[month]
    return _query_period(db, f"{month}-01", end)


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
    """手算表必须与独立 SQL 一致 —— oracle 自己先不能错。

    两张手算表都保留：V2_MONTHLY 是当前版出数口径，V1_MONTHLY 是
    目录 versions 变更历史里的历史口径 —— 都得能从原始事件复核出来。
    """
    assert _raw_monthly(scenario_db, attribution) == expected


# ---------------------------------------------------------------------------
# 1. 单版出数（R3）：任何期间都按当前版口径（own_period 归属）
# ---------------------------------------------------------------------------


def test_own_period_monthly_amounts_and_net(scenario_db: Path) -> None:
    """逐月核数：跨月退款留在退款月 2026-02（当前版 2.0.0 的归属语义）。

    历史 v1 归属（V1_MONTHLY）不再出数 —— 单版化后查询路径没有时代开关。
    """
    for month in MONTHS:
        result = _query_month(scenario_db, month)
        expected = V2_MONTHLY[month]
        assert result.status == "completed", result.limitations
        assert result.totals["M01"] == expected["payment"], month
        assert result.totals["M02"] == expected["refund"], month
        assert result.totals["M03"] == expected["net"], month
    # 两时代手算表确实不同 —— 出数只认当前版这张
    assert V2_MONTHLY["2026-01"]["net"] != V1_MONTHLY["2026-01"]["net"]


def _next_day(day: str) -> str:
    from datetime import date, timedelta

    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def test_keeps_the_cross_month_refund_on_the_refund_date(scenario_db: Path) -> None:
    """跨月退款留在退款发生日 2026-02-02，不被拉回支付日 2026-01-31。"""
    by_date = {}
    for day in ("2026-01-31", "2026-02-02"):
        result = query_metrics(
            QuerySpec(
                metric_ids=["M02"],
                period={"start": day, "end": _next_day(day), "tz": "Asia/Shanghai"},
            ),
            _ctx(),
            database_path=scenario_db,
            dataset_id="m0-c01-oracle",
        )
        by_date[day] = result.totals["M02"]
    assert by_date == {"2026-01-31": 1_000, "2026-02-02": 2_000}


# ---------------------------------------------------------------------------
# 2. 单版（R3）：任意期间都是当前版，不再按归属日期解析历史版本
# ---------------------------------------------------------------------------


def test_any_period_stamps_the_current_caliber_version(scenario_db: Path) -> None:
    """ValidatedSpec.metric_versions 恒为目录当前版 —— 变更点两侧不分叉。

    单版化后：查 2026-01 与查 2026-02 的版本标签完全一致（都是当前版），
    「按归属日期解析历史版本」的判定主体已消失；变更历史在目录 versions 里。
    """
    stamped: dict[str, dict[str, str]] = {}
    for month in MONTHS:
        end = {"2026-01": "2026-02-01", "2026-02": "2026-03-01"}[month]
        spec = QuerySpec(
            metric_ids=["M01", "M02", "M03"],
            period={"start": f"{month}-01", "end": end, "tz": "Asia/Shanghai"},
        )
        validated = validate_spec(spec, _ctx())
        stamped[month] = dict(validated.metric_versions)

    for month, labels in stamped.items():
        assert labels == {
            "M01": CURRENT_VERSION_BY_METRIC["M01"],
            "M02": CURRENT_VERSION_BY_METRIC["M02"],
            "M03": CURRENT_VERSION_BY_METRIC["M03"],
        }, f"{month} 应标当前版，实为 {labels}"
    # 变更点 2026-02-01 两侧不再一分为二
    assert stamped["2026-01"] == stamped["2026-02"]


# ---------------------------------------------------------------------------
# 3. 跨期对比：直接给差值，无漂移警告（漂移守卫已是休眠不变量）
# ---------------------------------------------------------------------------


def test_cross_period_comparison_gives_plain_difference_without_drift(
    scenario_db: Path,
) -> None:
    """两期同为当前版口径 → 对比就是差值，不再触发跨期漂移拦截。

    手算差值（V2_MONTHLY）：退款 2000−1000=1000；净收款 −2000−9000=−11000。
    """
    jan = _query_month(scenario_db, "2026-01")
    feb = _query_month(scenario_db, "2026-02")

    assert feb.totals["M02"] - jan.totals["M02"] == 1_000
    assert feb.totals["M03"] - jan.totals["M03"] == -11_000
    for label, result in (("2026-01", jan), ("2026-02", feb)):
        joined = "；".join(result.limitations)
        assert "漂移" not in joined, f"{label} 不该出现漂移警告: {joined}"
        # 版本标签随结果标注的也是当前版基准（ValidatedSpec.metric_versions）
        spec = QuerySpec(
            metric_ids=["M01", "M02", "M03"],
            period=dict(result.period_or_as_of),
        )
        validated = validate_spec(spec, _ctx())
        assert dict(validated.metric_versions)["M02"] == CURRENT_VERSION_BY_METRIC["M02"]
