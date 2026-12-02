"""Auth API: login/logout session semantics + /me session restore."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.main import create_app


def _app(tmp_path: Path) -> TestClient:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    return TestClient(create_app(settings, account_store=store))




# --- GET /api/me: session restore across page switches (2026-10-23) ---


def test_me_returns_identity_and_csrf_after_login(tmp_path) -> None:
    client = _app(tmp_path)
    r = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = r.json()["csrf_token"]
    me = client.get("/api/me")
    assert me.status_code == 200, me.text
    body = me.json()
    assert body["user_id"] == "ops_east"
    assert body["csrf_token"] == csrf, "me must return the session csrf for page restore"
    assert "run_analysis" in body["capabilities"]


def test_me_requires_session(tmp_path) -> None:
    client = _app(tmp_path)
    r = client.get("/api/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_me_invalid_after_logout(tmp_path) -> None:
    client = _app(tmp_path)
    r = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = r.json()["csrf_token"]
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert client.get("/api/me").status_code == 401


def test_login_rejects_oversized_password_before_scrypt(tmp_path) -> None:
    client = _app(tmp_path)
    response = client.post(
        "/api/auth/login",
        json={"username": "ops_east", "password": "x" * 10_000},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
