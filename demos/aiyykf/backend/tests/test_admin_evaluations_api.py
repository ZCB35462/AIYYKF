"""Admin evaluations API（计划 T16/T17 交界）：运行验证 → 证据入库 → 激活门禁。

stub profile 全部 skip 是诚实结果：门禁必须判 fail（no_case_executed），
绝不把没跑过的候选放行激活。
"""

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


def _wait_terminal(client: TestClient, job_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    body: dict = {}
    while time.time() < deadline:
        body = client.get(f"/api/admin/evaluations/runs/{job_id}").json()
        if body["state"] in ("succeeded", "failed", "cancelled"):
            return body
        time.sleep(0.1)
    raise AssertionError(f"eval run did not finish: {body}")


def test_stub_run_is_honest_fail_not_pass(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "permission_admin", "demo-admin")
    r = client.post(
        "/api/admin/evaluations/run",
        headers={"X-CSRF-Token": csrf},
        json={"suite": "dev", "profile": "stub", "request_id": "r1"},
    )
    assert r.status_code == 202, r.text
    run = r.json()
    assert run["suite"] == "dev"
    assert run["profile"] == "stub"

    final = _wait_terminal(client, run["job_id"])
    assert final["state"] == "succeeded"  # 运行本身完成……
    assert final["report"] is not None
    assert final["report"]["n_run"] == 0
    assert final["report"]["n_skip"] == final["report"]["n_total"]
    # ……但门禁诚实判 fail：没真跑的候选不得通过
    assert final["validation"] is not None
    assert final["validation"]["gate_result"] == "fail"
    assert final["validation"]["safe_error"] == "no_case_executed"


def test_run_idempotent_by_request_id(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "permission_admin", "demo-admin")
    payload = {
        "headers": {"X-CSRF-Token": csrf},
        "json": {"suite": "dev", "profile": "stub", "request_id": "dup-1"},
    }
    r1 = client.post("/api/admin/evaluations/run", **payload)
    r2 = client.post("/api/admin/evaluations/run", **payload)
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.json()["job_id"] == r2.json()["job_id"]


def test_run_records_evidence_for_candidate(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "permission_admin", "demo-admin")
    r = client.post(
        "/api/admin/evaluations/run",
        headers={"X-CSRF-Token": csrf},
        json={"suite": "dev", "profile": "stub", "request_id": "r-ev"},
    )
    run = r.json()
    final = _wait_terminal(client, run["job_id"])
    cand = final["candidate_hash"]
    assert cand
    v = client.get(f"/api/admin/evaluations/validations/{cand}")
    assert v.status_code == 200, v.text
    views = v.json()["validations"]
    assert len(views) >= 1
    assert all(view["candidate_hash"] == cand for view in views)


def test_run_requires_publish_config(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "technical_reviewer", "demo-tech")
    r = client.post(
        "/api/admin/evaluations/run",
        headers={"X-CSRF-Token": csrf},
        json={"suite": "dev", "profile": "stub", "request_id": "r-x"},
    )
    assert r.status_code == 403


def test_unknown_suite_rejected(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client, "permission_admin", "demo-admin")
    r = client.post(
        "/api/admin/evaluations/run",
        headers={"X-CSRF-Token": csrf},
        json={"suite": "made-up", "profile": "stub", "request_id": "r-u"},
    )
    assert r.status_code == 400
