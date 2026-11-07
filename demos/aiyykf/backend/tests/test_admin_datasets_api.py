"""Admin datasets/jobs API（计划 T03/T16）：生成任务、取消意图、校验报告、有权激活。"""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.main import create_app


def _app(tmp_path: Path) -> TestClient:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    return TestClient(app)


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _admin_csrf(client: TestClient) -> str:
    return _login(client, "permission_admin", "demo-admin")


def _wait_terminal(client: TestClient, job_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/admin/datasets/jobs/{job_id}").json()
        if body["state"] in ("succeeded", "failed", "cancelled"):
            return body
        time.sleep(0.1)
    raise AssertionError(f"job did not finish in time: {body}")


def test_generate_job_lifecycle(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _admin_csrf(client)
    r = client.post(
        "/api/admin/datasets/jobs",
        headers={"X-CSRF-Token": csrf},
        json={"request_id": "req-1", "dataset_name": "retail-demo-candidate"},
    )
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["state"] in ("accepted", "starting", "running", "succeeded")
    assert job["cancel_requested"] is False

    final = _wait_terminal(client, job["job_id"])
    assert final["state"] == "succeeded", final
    assert final["candidate_id"] == "retail-demo-candidate"

    candidate = tmp_path / "var" / "retail-demo-candidate" / "business.sqlite"
    assert candidate.is_file()

    report = client.get(f"/api/admin/datasets/jobs/{job['job_id']}/report")
    assert report.status_code == 200, report.text
    assert report.json()["ok"] is True


def test_same_request_id_returns_same_job(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _admin_csrf(client)
    payload = {
        "headers": {"X-CSRF-Token": csrf},
        "json": {"request_id": "req-dup", "dataset_name": "dup-candidate"},
    }
    r1 = client.post("/api/admin/datasets/jobs", **payload)
    r2 = client.post("/api/admin/datasets/jobs", **payload)
    assert r1.status_code == 202
    assert r2.status_code == 202
    assert r1.json()["job_id"] == r2.json()["job_id"]


def test_cancel_is_intent_not_terminal(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _admin_csrf(client)
    r = client.post(
        "/api/admin/datasets/jobs",
        headers={"X-CSRF-Token": csrf},
        json={"request_id": "req-cancel", "dataset_name": "cancel-candidate"},
    )
    job_id = r.json()["job_id"]
    c = client.post(
        f"/api/admin/datasets/jobs/{job_id}/cancel",
        headers={"X-CSRF-Token": csrf},
    )
    assert c.status_code == 202, c.text
    body = c.json()
    # 意图已记录；终态只能是 cancelled（不与 succeeded 并存）
    if body["state"] in ("accepted", "starting", "running"):
        assert body["cancel_requested"] is True
    else:
        assert body["state"] == "cancelled"
    final = _wait_terminal(client, job_id)
    assert final["state"] in ("cancelled", "succeeded")
    if final["state"] == "succeeded":
        assert final["cancel_requested"] is False


def test_activate_requires_validated_candidate(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _admin_csrf(client)
    # 未生成过的候选不可激活
    r = client.post(
        "/api/admin/datasets/activate",
        headers={"X-CSRF-Token": csrf},
        json={"dataset_id": "no-such-dataset"},
    )
    assert r.status_code in (400, 404)

    # 生成并通过校验后可激活，且立即影响分析数据集指向
    gen = client.post(
        "/api/admin/datasets/jobs",
        headers={"X-CSRF-Token": csrf},
        json={"request_id": "req-act", "dataset_name": "activate-candidate"},
    )
    job_id = gen.json()["job_id"]
    final = _wait_terminal(client, job_id)
    assert final["state"] == "succeeded"
    act = client.post(
        "/api/admin/datasets/activate",
        headers={"X-CSRF-Token": csrf},
        json={"dataset_id": "activate-candidate"},
    )
    assert act.status_code == 200, act.text
    assert act.json()["dataset_id"] == "activate-candidate"
    assert client.app.state.dataset_id == "activate-candidate"


def test_jobs_require_publish_config(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "technical_reviewer", "demo-tech")
    r = client.post(
        "/api/admin/datasets/jobs",
        headers={"X-CSRF-Token": csrf},
        json={"request_id": "req-x", "dataset_name": "x"},
    )
    assert r.status_code == 403
