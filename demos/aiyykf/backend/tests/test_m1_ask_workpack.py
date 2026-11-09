"""M1-V03 业务理解卡、适配答案与运行过程（计划 21 Task V03、Review Focus #3/#4）。

WorkPackage(kind, run_id, filters, facts, chart, limitations, source, events)：
- 单值/趋势/比较/对账/同名歧义/无数据/不支持/权限/金额与人数并列；
- 最小布局（单值不出图）、KPI/图/表/执行摘要**共享同一 run_id**；
- 无假图假数字：facts 与真实 totals 一致，图表数据只来自 facts，
  无数据时 facts 为空、不出图、不补 0；
- 执行摘要只投影真实事件与耗时，不输出模型思维链；
- 理解卡修改提交业务字段并重新走 QuerySpec 校验（物理视图/SQL 一律拒绝）。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app

PASSWORDS = {"ops_east": "demo-ops-east", "content_editor": "demo-content"}

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}
JAN_FEB = {"start": "2026-01-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}
NO_DATA = {"start": "2025-01-01", "end": "2025-02-01", "tz": "Asia/Shanghai"}


def _app(tmp_path: Path) -> tuple[TestClient, AccountStore]:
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
    return TestClient(app), store


def _login(client: TestClient, username: str) -> str:
    r = client.post(
        "/api/auth/login",
        json={"username": username, "password": PASSWORDS[username]},
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _query(client: TestClient, csrf: str, **payload) -> dict:
    r = client.post(
        "/api/analysis/query", json=payload, headers={"X-CSRF-Token": csrf}
    )
    return {"status_code": r.status_code, "body": r.json()}


def _work(body: dict) -> dict:
    assert "work_package" in body, sorted(body)
    return body["work_package"]


def _assert_shared_run(wp: dict, run_id: str) -> None:
    """KPI/图/表/执行摘要共享同一 run_id —— 不同源拼接就是造假。"""
    assert wp["run_id"] == run_id
    for fact in wp["facts"]:
        assert fact["run_id"] == run_id
    if wp["chart"] is not None:
        assert wp["chart"]["run_id"] == run_id
    for event in wp["events"]:
        assert event["run_id"] == run_id
    assert wp["source"]["run_id"] == run_id


# ---------------------------------------------------------------------------
# 单值：最小布局（不出图），数字来自真实 totals
# ---------------------------------------------------------------------------


def test_single_value_gives_minimal_layout_and_real_numbers(tmp_path: Path) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(
        client, csrf, metric_ids=["M01"], period=FEB, card_kind="single"
    )
    assert out["status_code"] == 200, out["body"]
    wp = _work(out["body"])
    assert wp["kind"] == "single"
    assert wp["chart"] is None  # 最小布局：单值不出图
    assert wp["facts"], wp
    total = out["body"]["totals"]["M01"]
    fact = next(f for f in wp["facts"] if f["metric_id"] == "M01")
    assert fact["value_cents"] == total  # 无假数字：与真实 totals 一致
    _assert_shared_run(wp, out["body"]["result_id"])


# ---------------------------------------------------------------------------
# 趋势：按月真实拆分，序列数字可与分期合计对账
# ---------------------------------------------------------------------------


def test_trend_chart_carries_only_real_series_points(tmp_path: Path) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(
        client, csrf, metric_ids=["M01"], period=JAN_FEB, card_kind="trend"
    )
    assert out["status_code"] == 200, out["body"]
    wp = _work(out["body"])
    assert wp["kind"] == "trend"
    chart = wp["chart"]
    assert chart is not None and chart["type"] == "line"
    assert chart["categories"] == ["2026-01", "2026-02"]
    series = chart["series"][0]
    assert len(series["data"]) == 2
    # 2 月是真实事实；1 月没有事实 → null，**不补 0 造假数字**
    assert series["data"][1] == out["body"]["totals"]["M01"]
    assert series["data"][0] is None
    # 月度合计与整期总量一致（同源数据，可对账）
    assert sum(v for v in series["data"] if v is not None) == out["body"]["totals"]["M01"]
    _assert_shared_run(wp, out["body"]["result_id"])


# ---------------------------------------------------------------------------
# 比较：两口径并列（同单位），各自真实
# ---------------------------------------------------------------------------


def test_compare_card_lists_each_metric_side_by_side(tmp_path: Path) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(
        client,
        csrf,
        metric_ids=["M01", "M02"],
        period=FEB,
        card_kind="compare",
    )
    assert out["status_code"] == 200, out["body"]
    wp = _work(out["body"])
    assert wp["kind"] == "compare"
    mids = {f["metric_id"] for f in wp["facts"]}
    assert {"M01", "M02"} <= mids
    for f in wp["facts"]:
        assert f["value_cents"] == out["body"]["totals"][f["metric_id"]]
    _assert_shared_run(wp, out["body"]["result_id"])


# ---------------------------------------------------------------------------
# 对账：净额由代码算（M01−M02），不由模型算
# ---------------------------------------------------------------------------


def test_reconcile_card_nets_by_code_not_by_model(tmp_path: Path) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(
        client,
        csrf,
        metric_ids=["M03", "M01", "M02"],
        period=FEB,
        card_kind="reconcile",
    )
    assert out["status_code"] == 200, out["body"]
    wp = _work(out["body"])
    assert wp["kind"] == "reconcile"
    net = next(f for f in wp["facts"] if f["metric_id"] == "M03")["value_cents"]
    # 独立期望：净额 = 支付 − 退款，由执行层派生（不是模型口算）
    assert net == out["body"]["totals"]["M01"] - out["body"]["totals"]["M02"]
    assert net == out["body"]["totals"]["M03"]
    # 对账卡带"代码算净额"限制说明，且不虚构第三张图
    assert any("净额" in s for s in wp["limitations"])
    _assert_shared_run(wp, out["body"]["result_id"])


# ---------------------------------------------------------------------------
# 同名歧义：业务澄清，不猜口径、不出数字/图
# ---------------------------------------------------------------------------


def test_ambiguous_business_term_asks_for_clarification(tmp_path: Path) -> None:
    from aiyykf.analysis.semantic_registry import (
        DimensionDef,
        MetricBinding,
        SemanticModel,
    )

    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")

    def _binding(mid: str, axis: str) -> MetricBinding:
        return MetricBinding(
            metric_id=mid,
            operator="sum",
            source_view="dm_payment_daily",
            source_column="metric_value",
            unit="cent",
            grain="transaction",
            time_axis=axis,
            caliber_version="1.0.0",
            effective_range=("1970-01-01", None),
        )

    # 「销售额」：目录别名指 M01，术语表又指 M02 —— 同名异义必须澄清
    model = SemanticModel(
        id="semantic-test-v1",
        revision=1,
        subject="现金域",
        view_refs=("dm_payment_daily", "dm_refund_daily"),
        metric_bindings={"M01": _binding("M01", "payment"), "M02": _binding("M02", "refund")},
        dimensions={"region": DimensionDef(name="region", column="region_code")},
        terms={"销售额": "M02"},
    )
    client.app.state.release_service = SimpleNamespace(active_model=lambda: model)

    r = client.post(
        "/api/analysis/ask",
        json={"question": "上月销售额是多少？", "use_real_model": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    wp = _work(r.json())
    assert wp["kind"] == "unsupported"
    assert wp["facts"] == []
    assert wp["chart"] is None  # 无假图假数字
    assert any("澄清" in s or "口径" in s for s in wp["limitations"])
    _assert_shared_run(wp, wp["run_id"])


# ---------------------------------------------------------------------------
# 无数据 / 不支持 / 权限：不补图表数字
# ---------------------------------------------------------------------------


def test_no_data_period_returns_empty_facts_and_no_chart(tmp_path: Path) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(client, csrf, metric_ids=["M01"], period=NO_DATA, card_kind="single")
    assert out["status_code"] == 200, out["body"]
    wp = _work(out["body"])
    assert wp["facts"] == [] or all(
        f["value_cents"] is None for f in wp["facts"]
    ), wp["facts"]
    assert wp["chart"] is None  # 无数据不补图
    assert any("无数据" in s for s in wp["limitations"])


def test_unsupported_dimension_is_rejected_not_guessed(tmp_path: Path) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(
        client,
        csrf,
        metric_ids=["M01"],
        period=FEB,
        group_by=["table_name"],  # 物理表名不是业务维度 —— 直接拒绝
    )
    assert out["status_code"] == 400, out["body"]
    assert "work_package" not in out["body"]


def test_physical_view_or_sql_in_card_is_rejected(tmp_path: Path) -> None:
    """理解卡只能提交业务字段；视图/SQL 重新校验时被拒。"""
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(
        client,
        csrf,
        metric_ids=["M01"],
        period=FEB,
        source_view="dm_payment_daily",  # extra="forbid"：物理来源不是业务字段
    )
    assert out["status_code"] in (400, 422), out["body"]
    assert "work_package" not in out["body"]
    out2 = _query(client, csrf, metric_ids=["M01"], period=FEB, sql="SELECT 1")
    assert out2["status_code"] in (400, 422), out2["body"]
    assert "work_package" not in out2["body"]


def test_permission_negative_returns_no_numbers(tmp_path: Path) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "content_editor")  # 无 run_analysis 能力
    out = _query(client, csrf, metric_ids=["M01"], period=FEB)
    assert out["status_code"] == 403, out["body"]
    text = json.dumps(out["body"], ensure_ascii=False)
    assert "value_cents" not in text and "work_package" not in text


# ---------------------------------------------------------------------------
# 金额与人数（计数）并列：混合单位不合并作图
# ---------------------------------------------------------------------------


def test_money_and_count_side_by_side_never_share_one_axis(tmp_path: Path) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(client, csrf, metric_ids=["M01", "M04"], period=FEB, card_kind="compare")
    assert out["status_code"] == 200, out["body"]
    wp = _work(out["body"])
    units = {f["unit"] for f in wp["facts"]}
    assert len(units) > 1, units  # cent 与 count 并列
    assert wp["chart"] is None  # 混合单位不合并作图（无假图）
    assert any("单位" in s for s in wp["limitations"])
    _assert_shared_run(wp, out["body"]["result_id"])


# ---------------------------------------------------------------------------
# 执行摘要：真实事件 + 耗时，无模型思维链
# ---------------------------------------------------------------------------


def test_execution_events_carry_real_events_and_durations_only(
    tmp_path: Path,
) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(client, csrf, metric_ids=["M01"], period=FEB)
    wp = _work(out["body"])
    assert wp["events"], wp["events"]
    for event in wp["events"]:
        # 只有真实事件与耗时 —— 不允许思维链/模型自由文本字段
        assert set(event) <= {"run_id", "stage", "status", "duration_ms", "rows"}
        assert isinstance(event["duration_ms"], (int, float))
        assert event["duration_ms"] >= 0
    text = json.dumps(wp["events"], ensure_ascii=False)
    for banned in ("thought", "reasoning", "思维", "内心", "chain"):
        assert banned not in text


# ---------------------------------------------------------------------------
# kind 由服务端校验：理解卡的比较方式与查询形状不符 → 明确拒绝
# ---------------------------------------------------------------------------


def test_card_kind_mismatch_is_rejected_by_revalidation(tmp_path: Path) -> None:
    client, _store = _app(tmp_path)
    csrf = _login(client, "ops_east")
    out = _query(client, csrf, metric_ids=["M01"], period=FEB, card_kind="trend")
    # 单指标整期没有时间拆分诉求之外：trend 合法（按月拆分）——先确认合法路径
    assert out["status_code"] == 200
    bad = _query(
        client,
        csrf,
        metric_ids=["M01"],
        period=FEB,
        group_by=["channel"],
        card_kind="single",  # single 与 group_by 形状不符
    )
    assert bad["status_code"] == 400, bad["body"]
    assert "work_package" not in bad["body"]
