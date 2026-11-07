"""Admin settings API: auth, masked views, save/clear, connectivity tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.main import create_app

ENV_KEYS = (
    "AIYYKF_MODEL_API_KEY",
    "AIYYKF_MODEL_BASE_URL",
    "AIYYKF_MODEL_NAME",
    "AIYYKF_EMBEDDING_PROVIDER",
    "AIYYKF_EMBEDDING_BASE_URL",
    "AIYYKF_EMBEDDING_API_KEY",
    "AIYYKF_EMBEDDING_MODEL",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _client(tmp_path):
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    client = TestClient(app)
    client.__enter__()
    client._account_store = store  # keep alive for teardown assertions
    yield client, app
    client.__exit__(None, None, None)


@pytest.fixture
def admin(tmp_path):
    yield from _client(tmp_path)


def _login(client, username, password):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _admin_headers(client):
    csrf = _login(client, "permission_admin", "demo-admin")
    return {"X-CSRF-Token": csrf}


# --- auth --------------------------------------------------------------------


def test_get_settings_requires_login(admin):
    client, _ = admin
    r = client.get("/api/admin/settings")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_get_settings_requires_publish_config(admin):
    client, _ = admin
    csrf = _login(client, "ops_east", "demo-ops-east")
    r = client.get("/api/admin/settings", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ACCESS_DENIED"


def test_put_settings_requires_csrf(admin):
    client, _ = admin
    csrf = _login(client, "permission_admin", "demo-admin")
    r = client.put(
        "/api/admin/settings",
        headers={"X-CSRF-Token": "wrong"},
        json={"model": {"model": "x"}},
    )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "CSRF_FAILED"


# --- views -------------------------------------------------------------------


def test_default_view_is_stub_and_hash_masked(admin):
    client, _ = admin
    r = client.get("/api/admin/settings", headers=_admin_headers(client))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["model"]["mode"] == "stub"
    assert body["model"]["api_key_set"] is False
    assert body["model"]["api_key_masked"] == ""
    assert body["embedding"]["effective_profile"] == "hash-v1"
    assert body["embedding"]["production_quality"] is False
    assert body["embedding"]["provider"] == "auto"


def test_save_model_settings_masks_key(admin):
    client, app = admin
    r = client.put(
        "/api/admin/settings",
        headers=_admin_headers(client),
        json={
            "model": {
                "api_key": "sk-secret-key-123456",
                "base_url": "https://api.deepseek.com",
                "model": "deepseek-flash",
            }
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] is True
    assert set(body["changed"]) == {
        "model.api_key",
        "model.base_url",
        "model.name",
    }
    view = body["settings"]["model"]
    assert view["mode"] == "real"
    assert view["api_key_set"] is True
    assert "sk-secret-key-123456" not in r.text  # never echoed in full
    assert view["api_key_masked"].startswith("sk-")
    assert view["sources"]["model.api_key"] == "db"

    # audit records key NAMES only, never values
    entries = app.state.audit.entries()
    update = [e for e in entries if e["action"] == "admin.settings.update"][-1]
    assert "sk-secret-key-123456" not in str(update)
    assert "model.api_key" in update["safe_details"]["changed"]


def test_clear_with_empty_string_falls_back(admin):
    client, _ = admin
    headers = _admin_headers(client)
    client.put(
        "/api/admin/settings",
        headers=headers,
        json={"model": {"model": "deepseek-flash", "base_url": "https://api.deepseek.com"}},
    )
    r = client.put(
        "/api/admin/settings",
        headers=headers,
        json={"model": {"model": "", "base_url": ""}},
    )
    assert r.status_code == 200, r.text
    assert "model.name" in r.json()["cleared"]
    view = r.json()["settings"]["model"]
    assert view["model"] == "" and view["base_url"] == ""
    assert view["sources"]["model.name"] == "default"


def test_save_embedding_sets_effective_profile(admin):
    client, _ = admin
    r = client.put(
        "/api/admin/settings",
        headers=_admin_headers(client),
        json={
            "embedding": {
                "base_url": "https://relay.example.com/v1",
                "model": "text-embedding-3-small",
                "api_key": "rk-abcdefgh12345678",
            }
        },
    )
    assert r.status_code == 200, r.text
    view = r.json()["settings"]["embedding"]
    assert view["effective_profile"] == "openai-compatible/text-embedding-3-small"
    assert view["production_quality"] is True
    assert view["api_key_masked"].startswith("rk-")


# --- validation ----------------------------------------------------------------


def test_reject_bad_base_url(admin):
    client, _ = admin
    r = client.put(
        "/api/admin/settings",
        headers=_admin_headers(client),
        json={"model": {"base_url": "ftp://not-http.example.com"}},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_SETTINGS"


def test_reject_embedding_base_without_model(admin):
    client, _ = admin
    r = client.put(
        "/api/admin/settings",
        headers=_admin_headers(client),
        json={"embedding": {"base_url": "https://relay.example.com/v1"}},
    )
    assert r.status_code == 422
    assert "必须同时配置" in r.json()["error"]["message"]


def test_reject_unknown_embedding_provider(admin):
    client, _ = admin
    r = client.put(
        "/api/admin/settings",
        headers=_admin_headers(client),
        json={"embedding": {"provider": "bogus"}},
    )
    assert r.status_code == 422


def test_reject_unknown_fields(admin):
    client, _ = admin
    r = client.put(
        "/api/admin/settings",
        headers=_admin_headers(client),
        json={"model": {"model": "x"}, "bogus_section": {}},
    )
    assert r.status_code == 422


# --- connectivity tests --------------------------------------------------------


def test_model_test_stub_mode(admin):
    client, _ = admin
    r = client.post(
        "/api/admin/settings/model/test",
        headers=_admin_headers(client),
        json={},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["mode"] == "stub"
    assert body["reply_excerpt"].startswith("[stub-answer]")


def test_model_test_unreachable_url_reports_error(admin):
    client, _ = admin
    r = client.post(
        "/api/admin/settings/model/test",
        headers=_admin_headers(client),
        json={
            "api_key": "sk-test-not-real",
            "base_url": "http://127.0.0.1:9",  # discard port: refused fast
            "model": "test-model",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is False and body["mode"] == "real"
    assert body["error"]


def test_embedding_test_hash_skipped(admin):
    client, _ = admin
    r = client.post(
        "/api/admin/settings/embedding/test",
        headers=_admin_headers(client),
        json={},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["ping"] == "skipped"
    assert body["profile_id"] == "hash-v1"
    assert body["production_quality"] is False


def test_embedding_test_base_without_model_skips(admin):
    client, _ = admin
    r = client.post(
        "/api/admin/settings/embedding/test",
        headers=_admin_headers(client),
        json={"base_url": "https://relay.example.com/v1"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is False and body["ping"] == "skipped"
    assert "必须同时提供" in body["error"]


def test_embedding_test_unreachable_url_fails(admin):
    client, _ = admin
    r = client.post(
        "/api/admin/settings/embedding/test",
        headers=_admin_headers(client),
        json={
            "base_url": "http://127.0.0.1:9",
            "model": "text-embedding-3-small",
            "api_key": "rk-not-real",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is False and body["ping"] == "failed"
    assert body["error"]


def test_saved_settings_drive_model_test(admin):
    client, _ = admin
    headers = _admin_headers(client)
    client.put(
        "/api/admin/settings",
        headers=headers,
        json={"model": {"model": "deepseek-flash", "base_url": "https://api.deepseek.com"}},
    )
    # no api_key saved → stub mode even though base_url/model set
    r = client.post("/api/admin/settings/model/test", headers=headers, json={})
    assert r.status_code == 200
    assert r.json()["mode"] == "stub"
    assert r.json()["model"] == "deepseek-flash"
