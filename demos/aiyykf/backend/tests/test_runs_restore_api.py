"""T04 恢复（诚实版）+ runs 列表：服务端校验归属/能力/数据集在位后返回快照。"""

from __future__ import annotations

import time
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


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _ask(client: TestClient, csrf: str, question: str) -> dict:
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": question},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _threads(client: TestClient) -> list[dict]:
    return client.get("/api/threads").json()["threads"]


def test_runs_list_shows_own_ask_runs(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    _ask(client, csrf, "2月支付金额是多少？")
    r = client.get("/api/runs")
    assert r.status_code == 200, r.text
    runs = r.json()["runs"]
    assert len(runs) >= 1
    top = runs[0]
    assert top["workspace"] == "analysis"
    assert top["state"] in ("completed", "needs_clarification", "failed")
    assert top["run_id"]


def test_run_detail_works_from_persisted_record(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    _ask(client, csrf, "2月净收款是多少？")
    run_id = _threads(client)[0]["thread_id"]
    r = client.get(f"/api/runs/{run_id}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["workspace"] == "analysis"
    # 他人 404（不泄露存在性）
    _login(client, "ops_west", "demo-ops-west")
    assert client.get(f"/api/runs/{run_id}").status_code == 404


def test_restore_own_thread_returns_snapshot(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    _ask(client, csrf, "2月支付金额是多少？")
    th = _threads(client)[0]
    r = client.post(f"/api/threads/{th['thread_id']}/restore")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["thread"]["question"] == "2月支付金额是多少？"
    assert body["thread"]["dataset_id"] == "toy-lifecycle-v1"
    assert body["dataset_available"] is True


def test_restore_others_thread_is_404(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    _ask(client, csrf, "2月净收款是多少？")
    th = _threads(client)[0]["thread_id"]
    _login(client, "ops_west", "demo-ops-west")
    assert client.post(f"/api/threads/{th}/restore").status_code == 404


def test_restore_stale_dataset_is_409(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    from aiyykf.core.identity import AccountStore

    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    # 直接登记一条指向已不存在数据集的历史
    store.record_thread(
        thread_id="th-stale",
        user_id="ops_east",
        workspace="analysis",
        title="陈旧记录",
        question="某期间查询？",
        answer="—",
        state="completed",
        dataset_id="vanished-dataset",
    )
    r = client.post("/api/threads/th-stale/restore")
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "RESTORE_UNAVAILABLE"


def test_restore_requires_login(tmp_path: Path) -> None:
    client = _app(tmp_path)
    assert client.post("/api/threads/th-x/restore").status_code == 401
