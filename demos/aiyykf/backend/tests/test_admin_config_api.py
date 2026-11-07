"""T24 follow-up: admin_config routes reachable over HTTP (not 404)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.main import create_app


def _client(tmp_path: Path) -> TestClient:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    return TestClient(app)


def _login(client: TestClient, user: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


_ACTIVATE_BODY = {"candidate_hash": "ab" * 32, "expected_base_revision": 0}
_ROLLBACK_BODY = {"release_id": "missing-release", "expected_base_revision": 0}


def test_activate_unauthenticated_is_401_not_404(tmp_path: Path) -> None:
    client = _client(tmp_path)
    r = client.post("/api/admin/config/activate", json=_ACTIVATE_BODY)
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_releases_unauthenticated_is_401_not_404(tmp_path: Path) -> None:
    client = _client(tmp_path)
    r = client.get("/api/admin/config/releases")
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_activate_without_publish_capability_is_403(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = client.post(
        "/api/admin/config/activate",
        headers={"X-CSRF-Token": csrf},
        json=_ACTIVATE_BODY,
    )
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "ACCESS_DENIED"


def test_releases_without_publish_capability_is_403(tmp_path: Path) -> None:
    client = _client(tmp_path)
    _login(client, "ops_east", "demo-ops-east")
    r = client.get("/api/admin/config/releases")
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "ACCESS_DENIED"


def test_releases_admin_is_200(tmp_path: Path) -> None:
    client = _client(tmp_path)
    _login(client, "permission_admin", "demo-admin")
    r = client.get("/api/admin/config/releases")
    assert r.status_code == 200, r.text
    assert r.json() == {"releases": []}


def test_activate_admin_after_validation_is_200(tmp_path: Path, seed_validation) -> None:
    client = _client(tmp_path)
    app = client.app
    seed_validation(
        app.state.evaluation_store,
        _ACTIVATE_BODY["candidate_hash"],
        "suite-1",
    )
    app.state.evaluation_store.validate(_ACTIVATE_BODY["candidate_hash"], "suite-1")
    csrf = _login(client, "permission_admin", "demo-admin")
    r = client.post(
        "/api/admin/config/activate",
        headers={"X-CSRF-Token": csrf},
        json=_ACTIVATE_BODY,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "active"
    assert body["candidate_hash"] == _ACTIVATE_BODY["candidate_hash"]
    assert body["revision"] == 1
