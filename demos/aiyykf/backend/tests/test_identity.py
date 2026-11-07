"""T02 identity: authorize, session, no client-granted scope."""

from __future__ import annotations

import pytest

from aiyykf.core.identity import AccessDenied, Identity, authorize


def make_identity(**overrides) -> Identity:
    base = {
        "user_id": "ops_east",
        "capabilities": frozenset({"run_analysis", "view_history", "submit_feedback"}),
        "data_scopes": frozenset({"CN-EAST"}),
        "doc_scopes": frozenset(),
        "grant_revision": 1,
    }
    base.update(overrides)
    return Identity(**base)


def test_authorize_allows_matching_capability_and_scope() -> None:
    ident = make_identity()
    authorize(ident, "run_analysis", resource="dataset:CN-EAST")


def test_authorize_denies_missing_capability() -> None:
    ident = make_identity()
    with pytest.raises(AccessDenied) as exc:
        authorize(ident, "manage_grants", resource="user:ops_east")
    assert exc.value.code == "ACCESS_DENIED"


def test_authorize_denies_scope_miss() -> None:
    ident = make_identity(data_scopes=frozenset({"CN-EAST"}))
    with pytest.raises(AccessDenied):
        authorize(ident, "run_analysis", resource="dataset:CN-WEST")


def test_client_cannot_grant_scope(client, ops_session) -> None:
    r = client.post(
        "/api/runs",
        headers={"X-CSRF-Token": ops_session["csrf"]},
        json={
            "workspace": "analysis",
            "message": "查数",
            "client_request_id": "r1",
            "user_id": "admin",
        },
    )
    assert r.status_code == 422
    body = r.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_login_then_me_reflects_server_identity(client, ops_session) -> None:
    r = client.get("/api/me")
    assert r.status_code == 200
    me = r.json()
    assert me["user_id"] == "ops_east"
    assert "run_analysis" in me["capabilities"]
    assert me["data_scopes"] == ["CN-EAST"]


def test_cross_user_run_not_readable(client) -> None:
    east = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    ).json()
    created = client.post(
        "/api/runs",
        headers={"X-CSRF-Token": east["csrf_token"]},
        json={
            "workspace": "analysis",
            "message": "上月净收",
            "client_request_id": "east-1",
        },
    )
    assert created.status_code == 202, created.text
    run_id = created.json()["run_id"]

    client.post(
        "/api/auth/logout",
        headers={"X-CSRF-Token": east["csrf_token"]},
    )
    west = client.post(
        "/api/auth/login", json={"username": "ops_west", "password": "demo-ops-west"}
    ).json()
    r = client.get(f"/api/runs/{run_id}")
    assert r.status_code in (403, 404)


def test_logout_invalidates_session(client) -> None:
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    ).json()
    client.post("/api/auth/logout", headers={"X-CSRF-Token": login["csrf_token"]})
    r = client.get("/api/me")
    assert r.status_code == 401
