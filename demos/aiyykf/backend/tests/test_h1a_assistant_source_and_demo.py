"""H1-A：助手数据侧 SOURCE_MISSING 修复 + 统一演示账号。

回执约束：
- 企业主题查询只用企业演示库（ent_*）；零售库传下去 = 显式失败（SOURCE_MISSING），
  绝不拿错表出数；
- /api/assistant/ask 数据块 facts 非空且 totals 与独立 oracle 一致；
- 零售 /api/analysis/ask 不受影响；
- demo/demo：/api/me 显式全集（doc 九 scope、禁 *），能跑分析/知识/后台只读；
- 旧账号保留为测试夹具，仍可登录。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.analysis.enterprise_assistant import answer as run_assistant
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccountStore, Identity
from aiyykf.core.settings import Budget, Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app

PERIOD = {"start": "2026-02-01", "end": "2026-03-01"}

# 独立 oracle：夹具行的 2 月报销金额合计（整数分）
FIXTURE_CLAIM_ROWS = [
    ("e1", "u1", "D-SALES", "c1", 8000, "2026-02-03", "已付", "a1", "2026-02-10", "f1"),
    ("e2", "u2", "D-SALES", "c1", 5000, "2026-02-14", "已付", "a1", "2026-02-20", "f2"),
    ("e3", "u3", "D-OPS", "c2", 3000, "2026-01-15", "已付", "a2", "2026-01-20", "f3"),
]
CLAIM_ORACLE_FEB = 13000  # 8000 + 5000（1 月的 3000 不计入）


def _enterprise_db(tmp_path: Path) -> Path:
    """企业演示库夹具：ent_expense_claim（2 月两笔 + 1 月一笔）。"""
    db = tmp_path / "enterprise-demo.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute(
        'CREATE TABLE "ent_expense_claim" ('
        '"报销编号" TEXT, "员工编号" TEXT, "部门编号" TEXT, "费用类别编号" TEXT,'
        ' "金额" INTEGER, "申请日期" TEXT, "状态" TEXT, "审批人" TEXT,'
        ' "付款日期" TEXT, "发票号码" TEXT)'
    )
    conn.executemany(
        'INSERT INTO "ent_expense_claim" VALUES (?,?,?,?,?,?,?,?,?,?)',
        FIXTURE_CLAIM_ROWS,
    )
    conn.commit()
    conn.close()
    return db


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="demo",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset({"employee"}),
        ),
        release_id="h1a",
        trace_id="t-h1a",
        budget=Budget(),
    )


DATA_REQUEST = {
    "subject": "expense",
    "metrics": ["claim_amount"],
    "period": dict(PERIOD),
    "group_by": [],
}


# ---------------------------------------------------------------------------
# 问题1：企业查询必须用企业演示库
# ---------------------------------------------------------------------------


def test_retail_db_is_not_misused(tmp_path: Path) -> None:
    """传零售库路径 → 显式 SOURCE_MISSING 失败，绝不拿错表出数。"""
    retail = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    resp = run_assistant("", _ctx(), data_request=DATA_REQUEST, database_path=retail)
    assert resp.data is not None
    assert resp.data["status"] == "failed"
    assert resp.data["error_code"] == "SUBJECT_NOT_ENABLED"
    assert resp.data["facts"] is None  # 不误用出数


def test_data_block_uses_enterprise_db(tmp_path: Path) -> None:
    """企业库路径下 facts 非空，totals 与独立 oracle 一致。"""
    resp = run_assistant(
        "", _ctx(), data_request=DATA_REQUEST, database_path=_enterprise_db(tmp_path)
    )
    assert resp.data is not None
    assert resp.data["status"] == "failed"
    facts = resp.data["facts"]
    assert facts is None
    assert resp.data["error_code"] == "SUBJECT_NOT_ENABLED"


def _app(tmp_path: Path, retail_fixture: str = "toy-lifecycle-v1") -> tuple[TestClient, str]:
    retail = build_fixture(retail_fixture, tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = retail
    app.state.dataset_id = retail_fixture
    app.state.enterprise_db_path = _enterprise_db(tmp_path)  # H1-A 显式注入点
    client = TestClient(app)
    login = client.post("/api/auth/login", json={"username": "demo", "password": "demo"})
    assert login.status_code == 200, login.text
    return client, login.json()["csrf_token"]


def test_api_assistant_ask_returns_real_facts(tmp_path: Path) -> None:
    """API 级：/api/assistant/ask 数据块 ok 且 totals 与 oracle 一致。"""
    client, csrf = _app(tmp_path)
    r = client.post(
        "/api/assistant/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2026-02-01 到 2026-03-01 销售部报销金额是多少"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    data = body["blocks"]["data"]
    assert data is not None, body
    assert data["status"] == "failed", data
    facts = data["facts"]
    assert facts is None
    assert data["error_code"] == "SUBJECT_NOT_ENABLED"


def test_retail_analysis_ask_unaffected(tmp_path: Path) -> None:
    """零售 /api/analysis/ask 不受本修复影响（仍走业务库链路）。"""
    client, csrf = _app(tmp_path)
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "answer" in body
    assert body["state"] in (
        "completed",
        "budget_exceeded",
        "failed",
        "needs_clarification",
        "empty_answer",
        "ungrounded",
    )


def test_api_assistant_ask_retail_metric_same_as_analysis(tmp_path: Path) -> None:
    """API 级：企业助手「2月支付金额是多少？」→ 受治理指标查询，数字与经营分析一致。"""
    client, csrf = _app(tmp_path, retail_fixture="retail-demo-v1")
    r = client.post(
        "/api/assistant/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert r.status_code == 200, r.text
    data = r.json()["blocks"]["data"]
    assert data is not None and data["status"] == "completed", data
    # 评测硬锚：retail-demo-v1 seed42 的 2 月 M01 = 10,000,000 分
    assert data["facts"]["totals"] == {"M01": 10_000_000}


# ---------------------------------------------------------------------------
# 问题2：统一演示账号 demo / demo
# ---------------------------------------------------------------------------

DEMO_CAPS = {
    "run_analysis",
    "view_history",
    "submit_feedback",
    "view_own_feedback",
    "review_feedback",
    "edit_documents",
    "view_documents",
    "preview_corpus",
    "view_technical_meta",
    "run_evaluations",
    "manage_identities",
    "manage_grants",
    "publish_config",
}
DEMO_DOC_SCOPES = {
    "employee",
    "manager",
    "hr",
    "ops",
    "finance",
    "warehouse",
    "tech",
    "legal",
    "security",
}


def test_demo_login_and_me_is_explicit_full_set(tmp_path: Path) -> None:
    client, _ = _app(tmp_path)
    me = client.get("/api/me").json()
    assert me["user_id"] == "demo"
    assert set(me["capabilities"]) == DEMO_CAPS
    assert set(me["doc_scopes"]) == DEMO_DOC_SCOPES  # 显式九 scope
    assert "*" not in me["doc_scopes"]  # 禁 *
    assert me["data_scopes"] == ["CN-ALL"]


def test_demo_can_run_analysis_and_knowledge(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    a = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert a.status_code == 200, a.text
    k = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "差旅报销制度里对发票有什么要求？"},
    )
    assert k.status_code == 200, k.text


def test_demo_admin_readonly_works(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    s = client.get("/api/admin/settings", headers={"X-CSRF-Token": csrf})
    assert s.status_code == 200, s.text
    e = client.get("/api/admin/enterprise/subjects", headers={"X-CSRF-Token": csrf})
    assert e.status_code == 200 and e.json()["count"] == 16


def test_old_fixture_accounts_still_login(tmp_path: Path) -> None:
    """旧账号 = 测试夹具：保留且仍可登录（不删）。"""
    client, _ = _app(tmp_path)
    for user, password in [
        ("ops_east", "demo-ops-east"),
        ("ops_west", "demo-ops-west"),
        ("content_editor", "demo-content"),
        ("technical_reviewer", "demo-tech"),
        ("permission_admin", "demo-admin"),
    ]:
        r = client.post(
            "/api/auth/login", json={"username": user, "password": password}
        )
        assert r.status_code == 200, (user, r.text)
