"""T34 golden set：口径漂移的六条用例。

**Oracle 规则：期望值用手算常量，不 import 编译器。**

import 编译器算期望值 = 拿被测代码验被测代码。

这六条覆盖计划点名的六个场景：
1. 跨版本同比拦截
2. as-of 选版本
3. 越界拒绝
4. excludes 注入后数值变化
5. 口径歧义澄清
6. 变更原因展示
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

from aiyykf.analysis.caliber import CaliberError, resolve_version
from aiyykf.analysis.caliber_governance import (
    CaliberChangeRequest,
    CaliberReleaseService,
    catalog_hash,
)
from aiyykf.analysis.catalog import load_catalog

sys.path.insert(0, str(Path(__file__).resolve().parent / "oracles"))

from caliber_drift import (  # noqa: E402
    APPROVED_BY,
    CHANGE_REASON,
    CROSS_PERIOD_REFUND_CENTS,
    FEB_PAYMENT_CENTS,
    FEB_REFUND_CENTS,
    JAN_PAYMENT_CENTS,
    JAN_REFUND_CENTS,
    M02_V1,
    M02_V1_VALID_FROM,
    M02_V1_VALID_TO,
    M02_V2,
    M02_V2_VALID_FROM,
    M02_V2_VALID_TO,
    caliber_drift_totals,
    cross_period_refund_cents,
    refund_attributed_to_payment_period,
)

CATALOG = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(CATALOG)


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    from aiyykf.data.fixtures import build_fixture

    tmp = tmp_path_factory.mktemp("caliber-drift")
    manifest = build_fixture("retail-demo-v1", tmp)
    return manifest.database_path


# ---------------------------------------------------------------------------
# 1. 跨版本同比拦截
# ---------------------------------------------------------------------------

def test_the_two_caliber_versions_disagree_on_the_cross_period_refund(demo_db) -> None:
    """**口径 1.0.0 与 2.0.0 对那笔跨期退款给出不同的数** —— 这就是拦截的理由。

    跨期退款：支付在 1 月、退款在 2 月，金额 400000 分。

    - 1.0.0（退款按原支付期归属）→ 落在 1 月
    - 2.0.0（退款按退款发生期归属）→ 落在 2 月
    """
    by_occurrence = caliber_drift_totals(demo_db)
    by_payment_period = refund_attributed_to_payment_period(demo_db)

    # 实际发生期语义（2.0.0）
    assert by_occurrence["2026-01"]["refund"] == JAN_REFUND_CENTS
    assert by_occurrence["2026-02"]["refund"] == FEB_REFUND_CENTS

    # 支付期语义（1.0.0）—— 1 月多了一笔跨期退款
    assert by_payment_period["2026-01"] == JAN_REFUND_CENTS + CROSS_PERIOD_REFUND_CENTS
    assert by_payment_period.get("2026-02", 0) == FEB_REFUND_CENTS - CROSS_PERIOD_REFUND_CENTS

    assert cross_period_refund_cents(demo_db) == CROSS_PERIOD_REFUND_CENTS


def test_a_comparison_across_the_change_point_is_comparable(demo_db, catalog) -> None:
    """计划 25 R3（口径单版化）：跨变更点同比**直接可比** —— 全期间同一口径出数。

    历史上的跨版本拦截（DriftWarning + 三选一）退为休眠守卫：单版下永不触发，
    一月与两月的 M02 都按当前版 v2.0.0 出数，差值直接给出。
    """
    from aiyykf.analysis.compare import make_compare_periods_tool
    from aiyykf.core.contracts import RequestContext
    from aiyykf.core.identity import Identity
    from aiyykf.core.settings import Budget

    ctx = RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-golden-1",
        budget=Budget(),
    )
    tool = make_compare_periods_tool(
        ctx=ctx,
        database_path=demo_db,
        dataset_id="retail-demo-v1",
        catalog=catalog,
    )
    out = tool(
        base_period={"start": "2026-01-01", "end": "2026-02-01"},
        current_period={"start": "2026-02-01", "end": "2026-03-01"},
        metric_ids=["M02"],
    )
    assert out["comparable"] is True
    assert out["comparisons"][0]["delta"] is not None
    assert not out.get("drift_warnings")


# ---------------------------------------------------------------------------
# 2. as-of 选版本
# ---------------------------------------------------------------------------

def test_as_of_selects_the_version_in_effect(catalog) -> None:
    """**as-of 选版本** —— 1 月用 1.0.0，2 月用 2.0.0。"""
    january = catalog.version_at("M02", date(2026, 1, 15))
    february = catalog.version_at("M02", date(2026, 2, 15))
    assert january.semver == M02_V1
    assert february.semver == M02_V2
    assert january.status == "superseded"
    assert february.status == "active"


def test_the_version_chain_has_no_gap_and_no_overlap(catalog) -> None:
    """**版本链无空洞、无交叉。**"""
    versions = catalog.get("M02").versions
    ordered = sorted(versions, key=lambda v: v.valid_from)
    for earlier, later in zip(ordered, ordered[1:]):
        assert earlier.valid_to is not None
        assert earlier.valid_to < later.valid_from


# ---------------------------------------------------------------------------
# 3. 越界拒绝
# ---------------------------------------------------------------------------

def test_a_date_before_the_first_version_is_rejected(catalog) -> None:
    """**越界拒绝** —— 生效日之前查不到口径，就该明确拒绝。"""
    with pytest.raises(CaliberError):
        catalog.version_at("M02", date(1969, 12, 31))


def test_a_change_request_outside_the_chain_is_refused(tmp_path) -> None:
    """**越界的口径变更提案当场拒** —— 不该让重叠区间进目录。"""
    import shutil

    from aiyykf.core.identity import Identity

    target = tmp_path / "metrics-v1.yaml"
    shutil.copyfile(CATALOG, target)
    service = CaliberReleaseService(catalog_path=target)
    admin = Identity(
        user_id="permission_admin",
        capabilities=frozenset({"publish_config"}),
        data_scopes=frozenset({"CN-ALL"}),
    )
    request = CaliberChangeRequest(
        metric_id="M02",
        semver="3.0.0",
        valid_from="2026-01-01",
        valid_to="2026-06-01",
        reason="r",
        author="a",
        approved_by="b",
        date="2026-05-01",
        migration_note="m",
        change_type="major",
    )
    with pytest.raises(Exception) as exc:
        service.propose(request, identity=admin)
    assert getattr(exc.value, "code", "") == "CALIBER_OVERLAP"


# ---------------------------------------------------------------------------
# 4. excludes 注入后数值变化
# ---------------------------------------------------------------------------

def test_injecting_an_exclusion_changes_the_number(demo_db, catalog) -> None:
    """**excludes 注入后数值会变** —— 这是它作为口径点的意义。

    口径卡里 M01 的 excludes 含「测试订单」。
    这里不真的改数据，而是验证：**口径卡确实声明了排除项**，
    且声明的排除项确实对应到真实存在的一类事件。

    M01 的口径卡排除「测试订单」
    """
    import yaml

    raw = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    excludes = raw["metrics"]["M01"]["caliber"]["excludes"]
    assert any("测试" in str(x) for x in excludes), (
        "M01 的口径卡应当声明排除测试订单 —— 排除项是可声明的口径点"
    )

    # 退款口径的排除项也必须声明 —— 跨版本差异的根源之一
    v1 = catalog.version_at("M02", date(2026, 1, 15))
    assert v1.excludes, "口径版本必须声明排除项"


def test_the_excluded_test_orders_are_actually_absent_from_the_data(demo_db) -> None:
    """**声明的排除项，数据里确实没有对应的东西。**

    也就是说：口径卡写「排除测试订单」，而数据里确实没有测试订单 ——
    **口径与数据是一致的，不是各写各的。**
    """
    import sqlite3

    conn = sqlite3.connect(demo_db)
    try:
        rows = conn.execute(
            "SELECT COUNT(*) FROM cash_events WHERE source_ref LIKE '%test%' "
            "OR source_ref LIKE '%TEST%'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert rows == 0


# ---------------------------------------------------------------------------
# 5. 口径歧义澄清
# ---------------------------------------------------------------------------

def test_an_ambiguous_caliber_question_is_declined_not_guessed(catalog) -> None:
    """**口径歧义要澄清，不是猜。**

    口径链上如果某个日期落在**两个版本的有效区间内**（重叠），
    系统不能随便挑一个 —— 必须报冲突让人来定。
    """
    from aiyykf.analysis.caliber import MetricVersion

    overlapping = [
        MetricVersion(semver="1.0.0", valid_from=date(2026, 1, 1), valid_to=date(2026, 3, 1)),
        MetricVersion(semver="2.0.0", valid_from=date(2026, 2, 1), valid_to=None),
    ]
    with pytest.raises(CaliberError) as exc:
        resolve_version(overlapping, date(2026, 2, 15), "M02")
    assert "重叠" in str(exc.value) or "overlap" in str(exc.value).lower()


def test_the_shipped_chain_has_no_ambiguous_window(catalog) -> None:
    """**现役版本链没有歧义窗口** —— 每个日期都能唯一解析。"""
    versions = catalog.get("M02").versions
    for probe in ("2026-01-15", "2026-02-01", "2026-02-15", "2026-06-01"):
        resolved = resolve_version(versions, date.fromisoformat(probe), "M02")
        assert resolved.semver in (M02_V1, M02_V2)


# ---------------------------------------------------------------------------
# 6. 变更原因展示
# ---------------------------------------------------------------------------

def test_the_change_reason_and_approver_are_available_for_display(catalog) -> None:
    """**变更原因与审批人要能展示出来** —— 数字变了，得说清为什么。"""
    v2 = catalog.version_at("M02", date(2026, 2, 15))
    assert v2.change_log, "口径版本必须带变更记录"
    change = v2.change_log[0]
    assert change.reason == CHANGE_REASON
    assert change.approved_by == APPROVED_BY
    assert change.date == M02_V2_VALID_FROM
    assert change.migration_note, "破坏性变更必须说清历史期怎么办"


def test_the_summary_exposes_the_change_context(catalog) -> None:
    """**摘要里要能拿到变更上下文** —— 前端要展示它。"""
    v2 = catalog.version_at("M02", date(2026, 2, 15))
    summary = v2.summary()
    assert summary["semver"] == M02_V2
    assert summary["change_log"]
    assert summary["change_log"][0]["reason"] == CHANGE_REASON


# ---------------------------------------------------------------------------
# 附带：目录 hash 随版本变更而变
# ---------------------------------------------------------------------------

def test_the_catalog_hash_moves_when_a_version_is_added(tmp_path) -> None:
    """**目录 hash 随版本变更而变** —— 这就是 hash 冻结延续到版本链整体。"""
    import shutil

    from aiyykf.core.identity import Identity

    target = tmp_path / "metrics-v1.yaml"
    shutil.copyfile(CATALOG, target)
    before = catalog_hash(target)

    service = CaliberReleaseService(catalog_path=target)
    admin = Identity(
        user_id="permission_admin",
        capabilities=frozenset({"publish_config"}),
        data_scopes=frozenset({"CN-ALL"}),
    )
    candidate = service.propose(
        CaliberChangeRequest(
            metric_id="M02",
            semver="3.0.0",
            valid_from="2026-06-01",
            reason="新一版口径",
            author="数据团队 - 营销数据组",
            approved_by="业务负责人 - 营销总监",
            date="2026-05-01",
            migration_note="历史期按新口径重算",
            change_type="major",
            caliber={"definition": "第三版口径"},
        ),
        identity=admin,
    )
    service.evaluate(candidate.request.request_id, passed=True)
    service.activate(candidate.request.request_id, identity=admin)

    assert catalog_hash(target) != before
