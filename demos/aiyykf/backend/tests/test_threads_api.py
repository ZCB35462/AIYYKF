"""Threads API (计划 /history)：本人问答记录入 app_state，GET /api/threads 列表与详情。

LangGraph checkpoint 恢复（T04 完整版）后续接入；本切片先让"我的历史"有真实服务端数据。
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app


def _app(tmp_path: Path) -> TestClient:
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
    return TestClient(app)


def _login(client: TestClient, username: str = "ops_east") -> str:
    passwords = {
        "ops_east": "demo-ops-east",
        "ops_west": "demo-ops-west",
    }
    r = client.post(
        "/api/auth/login",
        json={"username": username, "password": passwords[username]},
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def test_ask_records_thread_for_owner(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client)
    ask = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert ask.status_code == 200, ask.text

    r = client.get("/api/threads")
    assert r.status_code == 200, r.text
    threads = r.json()["threads"]
    assert len(threads) >= 1
    top = threads[0]
    assert top["workspace"] == "analysis"
    assert top["question"] == "2月支付金额是多少？"
    assert top["user_id"] == "ops_east"
    assert top["thread_id"]
    assert top["created_at"]

    detail = client.get(f"/api/threads/{top['thread_id']}")
    assert detail.status_code == 200, detail.text
    body = detail.json()["thread"]
    assert body["question"] == "2月支付金额是多少？"
    assert "answer" in body


def test_threads_are_private_to_owner(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "ops_east")
    client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月净收款是多少？"},
    )
    _login(client, "ops_west")
    others = client.get("/api/threads").json()["threads"]
    assert all(t["user_id"] != "ops_east" for t in others)


def test_threads_require_login(tmp_path: Path) -> None:
    client = _app(tmp_path)
    r = client.get("/api/threads")
    assert r.status_code == 401


def test_thread_records_real_dataset_id(tmp_path: Path) -> None:
    """审查修复（Important A）：历史元数据必须来自真实状态，不得伪造。"""
    client = _app(tmp_path)
    csrf = _login(client)
    client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    top = client.get("/api/threads").json()["threads"][0]
    assert top["dataset_id"] == "toy-lifecycle-v1"
