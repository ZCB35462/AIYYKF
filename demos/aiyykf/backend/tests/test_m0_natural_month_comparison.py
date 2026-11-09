"""M0-C02 自然月比较与可比性门禁测试。

Global Constraints（13-M0 计划）：期间 Asia/Shanghai 左闭右开；自然月比较与
等长窗口是**不同模式**；未知/缺失/零区分；不新增 IFERROR 式遮错。

本文件固定的行为：
- 2026-02 对比的基期是**完整自然月 2026-01**（31 天），不是"本期减 30 天"
  （2026-01-02~2026-02-01 的 30 天窗口）—— 服务端推导，前端不得自行倒推。
- 等长窗口模式：基期与本期等长（本期 28 天 → 基期 2026-01-04~2026-02-01）。
- 基期为零：增长率/比值为 null，不给假 0%。
- 跨口径版本：不出裸差值（delta_cents 为 null）。
- 混合单位/币种：显式拒绝（ComparabilityError → 400）。
- /change-hint 的"可比"标志只是客户端声明，服务端一律按结构化事实重算；
  伪造"可比"不能通过核验，缺事实 fail-closed 判不可比。
- 未实现的"口径重算"（recompute_new/recompute_old）明确返回不支持，不做假重算。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.compare import PeriodComparison, make_compare_periods_tool
from aiyykf.analysis.comparison import (
    ComparabilityError,
    PeriodSpan,
    SideFacts,
    complete_comparison,
    evaluate_change,
    recheck_comparability,
    remedy_status,
    resolve_base_period,
)
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccountStore, Identity
from aiyykf.core.settings import Budget, Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

JAN_2026 = PeriodSpan(date(2026, 1, 1), date(2026, 2, 1))  # 完整自然月，31 天
FEB_2026 = PeriodSpan(date(2026, 2, 1), date(2026, 3, 1))  # 完整自然月，28 天
MINUS_30 = PeriodSpan(date(2026, 1, 2), date(2026, 2, 1))  # "本期减 30 天"的错误基期


def _facts(
    cents: int | None,
    period: PeriodSpan | None,
    *,
    version: str = "1.0.0",
    unit: str = "cent",
    currency: str = "CNY",
    metric_ids: tuple[str, ...] = ("M01",),
) -> SideFacts:
    return SideFacts(
        cents=cents,
        period=period,
        metric_ids=metric_ids,
        version=version,
        unit=unit,
        currency=currency,
    )


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-m0-c02",
        budget=Budget(),
    )


def _client(tmp_path: Path) -> tuple[TestClient, str]:
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-ALL' WHERE user_id='ops_east'")
    conn.commit()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    client = TestClient(app)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert login.status_code == 200
    return client, login.json()["csrf_token"]


def _post_hint(client: TestClient, csrf: str, **payload):
    return client.post(
        "/api/analysis/change-hint", headers={"X-CSRF-Token": csrf}, json=payload
    )


FORGED_ALL_TRUE = {
    "same_scope": True,
    "same_metric": True,
    "same_snapshot": True,
    "complete_periods": True,
    "quality_ok": True,
}


def _side_json(cents: int | None, period: PeriodSpan | None, **kw) -> dict:
    return {
        "cents": cents,
        "period": {"start": period.start.isoformat(), "end": period.end.isoformat()}
        if period
        else None,
        "metric_ids": list(kw.get("metric_ids", ("M01",))),
        "version": kw.get("version", "1.0.0"),
        "unit": kw.get("unit", "cent"),
        "currency": kw.get("currency", "CNY"),
    }


def _tool(tmp_path: Path):
    catalog = load_catalog(
        Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    )
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    return make_compare_periods_tool(
        ctx=_ctx(), database_path=db, dataset_id="toy-lifecycle-v1", catalog=catalog
    )


# ---------------------------------------------------------------------------
# 自然月 vs 等长窗口：两种模式不能混
# ---------------------------------------------------------------------------


def test_natural_month_base_is_the_previous_complete_month() -> None:
    """2026-02 对比的基期是完整自然月 2026-01（31 天），不是 28/30 天窗口。"""
    base = resolve_base_period(FEB_2026, "natural_month")
    assert base == JAN_2026
    assert base.days == 31
    assert FEB_2026.days == 28  # 自然月模式两期天数本来就不同 —— 不是等长窗口


def test_natural_month_base_is_not_derived_by_subtracting_30_days() -> None:
    """禁止"本期减 30 天"：2 月的基期不是 2026-01-02 起的 30 天窗口。"""
    assert resolve_base_period(FEB_2026, "natural_month") != MINUS_30
    # 30 天伪基期不是完整自然月：服务端判不可比，理由里给出正确基期
    comparability = recheck_comparability(
        "natural_month", _facts(100000, MINUS_30), _facts(80000, FEB_2026)
    )
    assert comparability.ready is False
    assert comparability.complete_periods is False
    assert "2026-01-01" in comparability.reason  # 应有基期是完整自然月 2026-01


def test_natural_month_requires_a_complete_current_month() -> None:
    """本期不是完整自然月（1 日~下月 1 日，左闭右开）就不能按自然月比较。"""
    with pytest.raises(ComparabilityError) as exc:
        resolve_base_period(PeriodSpan(date(2026, 2, 1), date(2026, 2, 15)), "natural_month")
    assert exc.value.code == "NOT_NATURAL_MONTH"


def test_equal_length_mode_uses_the_same_length_window() -> None:
    """等长窗口模式：基期 2026-01-04~2026-02-01，与本期各 28 天。"""
    base = resolve_base_period(FEB_2026, "equal_length")
    assert base == PeriodSpan(date(2026, 1, 4), date(2026, 2, 1))
    assert base.days == FEB_2026.days == 28


def test_the_two_period_modes_are_not_interchangeable() -> None:
    """自然月对（31≠28 天）在等长模式下不可比；等长对在自然月模式下也不可比。"""
    comparability = recheck_comparability(
        "equal_length", _facts(100000, JAN_2026), _facts(80000, FEB_2026)
    )
    assert comparability.complete_periods is False
    assert comparability.ready is False
    comparability2 = recheck_comparability(
        "natural_month",
        _facts(100000, PeriodSpan(date(2026, 1, 4), date(2026, 2, 1))),
        _facts(80000, FEB_2026),
    )
    assert comparability2.complete_periods is False


# ---------------------------------------------------------------------------
# 基期为零 / 跨口径版本
# ---------------------------------------------------------------------------


def test_zero_base_growth_rate_is_null_not_zero() -> None:
    """基期为 0：增长率/比值为 null；变化提示不适用，不给假 0%。"""
    comparison = PeriodComparison(
        metric_id="M01", metric_name="支付成功金额", base_value=0, current_value=100
    )
    assert comparison.ratio is None
    assert comparison.growth_rate is None
    hint = evaluate_change(0, 100, complete_comparison())
    assert hint.state == "not_applicable"
    assert hint.delta_cents is None
    assert hint.growth_rate is None


def test_cross_version_comparison_yields_no_bare_delta() -> None:
    """跨口径版本：即使客户端声明"可比"，也不出裸差值。"""
    comparability = recheck_comparability(
        "natural_month",
        _facts(100000, JAN_2026, version="1.0.0"),
        _facts(80000, FEB_2026, version="2.0.0"),
    )
    assert comparability.ready is False
    assert comparability.same_metric_version is False
    assert "版本" in comparability.reason
    hint = evaluate_change(100000, 80000, comparability)
    assert hint.state == "not_applicable"
    assert hint.delta_cents is None  # 不出裸差值
    assert hint.growth_rate is None


# ---------------------------------------------------------------------------
# 混合单位/币种拒绝
# ---------------------------------------------------------------------------


def test_mixed_units_are_refused() -> None:
    """金额（分）和件数不能比 —— 显式拒绝（ComparabilityError → 400）。"""
    with pytest.raises(ComparabilityError) as exc:
        recheck_comparability(
            "natural_month",
            _facts(100000, JAN_2026, unit="cent"),
            _facts(80000, FEB_2026, unit="件"),
        )
    assert exc.value.code == "MIXED_UNITS"

    with pytest.raises(ComparabilityError) as exc2:
        recheck_comparability(
            "natural_month",
            _facts(100000, JAN_2026, currency="CNY"),
            _facts(80000, FEB_2026, currency="USD"),
        )
    assert exc2.value.code == "MIXED_CURRENCY"


def test_change_hint_refuses_mixed_units(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = _post_hint(
        client,
        csrf,
        base_cents=100000,
        current_cents=80000,
        comparability=FORGED_ALL_TRUE,
        period_mode="natural_month",
        base=_side_json(100000, JAN_2026, unit="cent"),
        current=_side_json(80000, FEB_2026, unit="件"),
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "MIXED_UNITS"


# ---------------------------------------------------------------------------
# /change-hint：服务端重算，不信任客户端"可比"标志
# ---------------------------------------------------------------------------


def test_change_hint_forged_comparable_flag_is_recomputed_by_the_server(
    tmp_path: Path,
) -> None:
    """客户端把 5 个可比标志全写 True 也没用：缺事实 fail-closed，伪造证据被驳回。"""
    client, csrf = _client(tmp_path)

    # 伪造 1：只有"可比"标志，没有任何结构化事实 → 无法核验，fail-closed 不可比
    r1 = _post_hint(
        client,
        csrf,
        base_cents=100000,
        current_cents=80000,
        comparability=FORGED_ALL_TRUE,
    )
    assert r1.status_code == 200, r1.text
    body1 = r1.json()
    assert body1["state"] == "not_applicable"
    assert body1["delta_cents"] is None
    assert body1["comparability"]["ready"] is False

    # 伪造 2：事实里的基期是"减 30 天"伪窗口（不是完整自然月 2026-01）
    r2 = _post_hint(
        client,
        csrf,
        base_cents=100000,
        current_cents=80000,
        comparability=FORGED_ALL_TRUE,
        period_mode="natural_month",
        base=_side_json(100000, MINUS_30),
        current=_side_json(80000, FEB_2026),
    )
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert body2["state"] == "not_applicable"
    assert body2["delta_cents"] is None
    assert "2026-01-01" in body2["comparability"]["reason"]  # 理由给出正确基期

    # 伪造 3：跨口径版本的事实
    r3 = _post_hint(
        client,
        csrf,
        base_cents=100000,
        current_cents=80000,
        comparability=FORGED_ALL_TRUE,
        period_mode="natural_month",
        base=_side_json(100000, JAN_2026, version="1.0.0"),
        current=_side_json(80000, FEB_2026, version="2.0.0"),
    )
    assert r3.status_code == 200, r3.text
    body3 = r3.json()
    assert body3["state"] == "not_applicable"
    assert body3["delta_cents"] is None
    assert "版本" in body3["reason"] + body3["comparability"]["reason"]


def test_change_hint_accepts_a_server_verified_natural_month_comparison(
    tmp_path: Path,
) -> None:
    """结构化事实齐备且同口径 → 服务端核验通过，契约带 period_mode/区间/理由。"""
    client, csrf = _client(tmp_path)
    r = _post_hint(
        client,
        csrf,
        base_cents=100000,
        current_cents=80000,
        comparability=FORGED_ALL_TRUE,  # 即使客户端声明，服务端也只认事实
        period_mode="natural_month",
        base=_side_json(100000, JAN_2026),
        current=_side_json(80000, FEB_2026),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "hit"
    assert body["delta_cents"] == 20000
    assert body["growth_rate"] == pytest.approx(-0.2)
    # 结构化契约：period_mode + 基期/本期区间 + 可比理由
    assert body["period_mode"] == "natural_month"
    assert body["base_period"] == {"start": "2026-01-01", "end": "2026-02-01"}
    assert body["current_period"] == {"start": "2026-02-01", "end": "2026-03-01"}
    assert "完整自然月" in body["comparability"]["reason"]


def test_recompute_remedy_is_explicitly_not_supported(tmp_path: Path) -> None:
    """用户选"重算"：当前未实现就明确返回不支持，不给假按钮/假重算值。"""
    assert remedy_status("recompute_new")["supported"] is False
    assert remedy_status("recompute_old")["supported"] is False
    assert remedy_status("annotate")["supported"] is True

    client, csrf = _client(tmp_path)
    r = _post_hint(
        client,
        csrf,
        base_cents=100000,
        current_cents=80000,
        comparability=FORGED_ALL_TRUE,
        period_mode="natural_month",
        base=_side_json(100000, JAN_2026),
        current=_side_json(80000, FEB_2026),
        remedy="recompute_new",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "not_applicable"
    assert body["delta_cents"] is None
    assert body["remedy_supported"] is False
    assert "不支持" in body["remedy_reason"] or "未实现" in body["remedy_reason"]


def test_compare_periods_marks_an_unsupported_recompute(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    out = tool(
        base_period={"start": "2026-01-01", "end": "2026-02-01"},
        current_period={"start": "2026-02-01", "end": "2026-03-01"},
        metric_ids=["M01"],
        period_mode="natural_month",
        remedy="recompute_old",
    )
    assert out["remedy"]["supported"] is False
    assert out["comparable"] is False
    assert out["comparisons"][0]["delta"] is None  # 不给伪造的重算差值
    assert out["blocked_reason"]


# ---------------------------------------------------------------------------
# compare_periods：基期由服务端推导 + 期间契约进结构化输出
# ---------------------------------------------------------------------------


def test_compare_periods_derives_the_base_period_server_side(tmp_path: Path) -> None:
    """基期缺省时由服务端按 period_mode 推导 —— 前端不得自行"减 30 天"。"""
    tool = _tool(tmp_path)
    out = tool(
        current_period={"start": "2026-02-01", "end": "2026-03-01"},
        metric_ids=["M01"],
        period_mode="natural_month",
    )
    assert out["ok"] is True, out
    assert out["period_mode"] == "natural_month"
    assert out["base_period"] == {"start": "2026-01-01", "end": "2026-02-01"}
    assert out["current_period"] == {"start": "2026-02-01", "end": "2026-03-01"}
    assert "服务端推导" in out["comparability_reason"]


def test_compare_periods_rejects_a_thirty_day_pseudo_base(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    bad = tool(
        base_period={"start": "2026-01-02", "end": "2026-02-01"},
        current_period={"start": "2026-02-01", "end": "2026-03-01"},
        metric_ids=["M01"],
        period_mode="natural_month",
    )
    assert bad["ok"] is False
    assert bad["code"] == "PERIOD_NOT_COMPARABLE"
    assert "2026-01-01" in bad["message"]  # 明确给出应有基期（完整自然月）


def test_compare_periods_equal_length_window(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    out = tool(
        current_period={"start": "2026-02-01", "end": "2026-03-01"},
        metric_ids=["M01"],
        period_mode="equal_length",
    )
    assert out["ok"] is True, out
    assert out["base_period"] == {"start": "2026-01-04", "end": "2026-02-01"}
    assert "等长" in out["comparability_reason"]

    # 等长模式下塞进自然月对（31≠28 天）→ 拒绝
    bad = tool(
        base_period={"start": "2026-01-01", "end": "2026-02-01"},
        current_period={"start": "2026-02-01", "end": "2026-03-01"},
        metric_ids=["M01"],
        period_mode="equal_length",
    )
    assert bad["ok"] is False
    assert bad["code"] == "PERIOD_NOT_COMPARABLE"
