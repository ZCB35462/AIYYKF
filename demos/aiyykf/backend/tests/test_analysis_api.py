"""T08 API: analysis query → render_analysis → business JSON (no SQL)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app


def _client(tmp_path: Path) -> tuple[TestClient, Path]:
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    # toy events are region CN-ALL — broaden demo ops scope for this API suite
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-ALL' WHERE user_id='ops_east'")
    conn.commit()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    client = TestClient(app)
    return client, db


def _login(client: TestClient) -> str:
    r = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert r.status_code == 200
    return r.json()["csrf_token"]


def test_analysis_query_returns_rendered_view(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_ids": ["M01", "M02", "M03"],
            "period": {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
            "claims": [
                {"kind": "explain", "text": "支付约为 300 元", "result_refs": ["auto"]}
            ],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["contains_sql"] is False
    assert body["kpis"]
    cents = {k["metric_id"]: k["value_cents"] for k in body["kpis"]}
    assert cents["M01"] == 30000
    assert cents["M02"] == 10000
    assert cents["M03"] == 20000
    # 2026-10-24 产品裁定：/query 响应携带真实执行 SQL（只读 SELECT，前端技术核对区用）；
    # contains_sql=False 语义不变——模型回答正文仍禁止出现 SQL
    sql = body["sql"]
    assert sql and all(
        stmt.lstrip().upper().startswith("SELECT")
        for stmt in sql.split(";")
        if stmt.strip()
    )


def test_analysis_query_requires_auth(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    r = client.post(
        "/api/analysis/query",
        json={"metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}},
    )
    assert r.status_code in (401, 403)


def test_analysis_change_hint_endpoint(tmp_path: Path) -> None:
    """C02 起 /change-hint 由服务端按结构化事实**重算**可比性，不信任客户端
    「可比」标志：只发标志、不发事实 → 无法核验，不得返回 hit（fail-closed）。"""
    client, _ = _client(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/change-hint",
        headers={"X-CSRF-Token": csrf},
        json={
            "base_cents": 100000,
            "current_cents": 80000,
            "comparability": {
                "same_scope": True,
                "same_metric": True,
                "same_snapshot": True,
                "complete_periods": True,
                "quality_ok": True,
            },
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] != "hit"  # 伪造「可比」不再生效
    assert r.json()["delta_cents"] is None


def test_change_hint_with_server_verifiable_facts_hits(tmp_path: Path) -> None:
    """补齐服务端可核验的两期事实（区间/版本/单位/币种）→ 正常给变化提示，
    证明服务端重算不是一刀切拒绝。"""
    client, _ = _client(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/change-hint",
        headers={"X-CSRF-Token": csrf},
        json={
            "base_cents": 100000,
            "current_cents": 80000,
            # 即使给了也只是客户端声明；服务端结论只认下面的结构化事实
            "comparability": {
                "same_scope": True,
                "same_metric": True,
                "same_snapshot": True,
                "complete_periods": True,
                "quality_ok": True,
            },
            "period_mode": "natural_month",
            "base": {
                "cents": 100000,
                "period": {"start": "2026-01-01", "end": "2026-02-01"},
                "metric_ids": ["M01"],
                "version": "1.0.0",
                "unit": "cent",
                "currency": "CNY",
            },
            "current": {
                "cents": 80000,
                "period": {"start": "2026-02-01", "end": "2026-03-01"},
                "metric_ids": ["M01"],
                "version": "1.0.0",
                "unit": "cent",
                "currency": "CNY",
            },
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "hit"
    assert r.json()["delta_cents"] == 20000


def test_analysis_query_invalid_metric_returns_400_not_500(tmp_path: Path) -> None:
    """Regression (2026-10-24): unknown metric / invalid QuerySpec must be a
    400 with its error code — the UI showed 查询失败 (500) before."""
    client, _ = _client(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_ids": ["M99"],
            "period": {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
            "claims": [],
        },
    )
    assert r.status_code == 400, r.text
    assert r.json()["error"]["code"] == "UNSUPPORTED_METRIC"
    assert "M99" in r.json()["error"]["message"]


def test_change_hint_requires_csrf(tmp_path: Path) -> None:
    """Consistency fix (2026-10-24): /change-hint is a write-shaped POST and
    must enforce the same CSRF check as /query — logged in, wrong token → 403."""
    client, _ = _client(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/analysis/change-hint",
        headers={"X-CSRF-Token": "wrong-token"},
        json={
            "base_cents": 20000,
            "current_cents": 0,
            "comparability": {
                "same_scope": True,
                "same_metric": True,
                "same_snapshot": True,
                "complete_periods": True,
                "quality_ok": True,
            },
        },
    )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "CSRF_FAILED"


def test_grouped_query_returns_dim_rows(tmp_path: Path) -> None:
    """审查修复（wave2 下钻）：group_by 必须反映到 table_rows 的维度列。"""
    client, _db = _client(tmp_path)
    # 渠道维度需要带 channel 的演示数据集（toy 金标准只有 channel=all）
    retail = build_fixture("retail-demo-v1", tmp_path / "retail").database_path
    client.app.state.business_db_path = retail
    client.app.state.dataset_id = "retail-demo-v1"
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_ids": ["M03"],
            "period": {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
            "claims": [],
            "group_by": ["channel"],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    rows = body["table_rows"]
    assert len(rows) >= 2, rows
    assert all("channel" in row for row in rows), rows
    # 2026-10-24 维度中文化：rows 输出中文渠道值
    assert {row["channel"] for row in rows} == {"线上", "线下"}


def test_query_bad_dimension_is_400_not_500(tmp_path: Path) -> None:
    """QA 回归（ISSUE-1）：未支持维度过滤必须 400 DIM_UNAVAILABLE，不得 500。
    Found by /qa on 2026-10-24. Report: .gstack/qa-reports/run-20261024-qa/
    2026-10-24 维度表扩充后 store 已是合法维度（schema v2），改用真正未映射的 customer。"""
    client, _db = _client(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_ids": ["M01"],
            "period": {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
            "claims": [],
            "filters": [{"field": "customer", "op": "eq", "value": "cus-1"}],
        },
    )
    assert r.status_code == 400, r.text
    assert r.json()["error"]["code"] == "DIM_UNAVAILABLE"


def test_change_hint_missing_base_is_not_applicable(tmp_path: Path) -> None:
    """QA 回归（ISSUE-2）：缺 base 的 change-hint 应 200 not_applicable，不得 422。
    Found by /qa on 2026-10-24. Report: .gstack/qa-reports/run-20261024-qa/"""
    client, _db = _client(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]
    r = client.post(
        "/api/analysis/change-hint",
        headers={"X-CSRF-Token": csrf},
        json={
            "base_cents": None,
            "current_cents": 8000000,
            "comparability": {
                "same_scope": True,
                "same_metric": True,
                "same_snapshot": True,
                "complete_periods": True,
                "quality_ok": True,
            },
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "not_applicable"


def test_catalog_endpoint_returns_chinese_names(tmp_path: Path) -> None:
    """前端显示中文名（用户反馈）：目录接口提供指标中文名。Found by user 2026-10-24."""
    client, _db = _client(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]
    r = client.get("/api/analysis/catalog", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    body = r.json()
    names = {m["metric_id"]: m["name"] for m in body["metrics"]}
    assert names.get("M03") == "期间净收款"
    assert names.get("M01") == "支付成功金额"
    assert "channel" in body["dimensions"]
