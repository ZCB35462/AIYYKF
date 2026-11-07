"""T07 chat API: natural language → AnalysisRunner → grounded answer."""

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


def test_ask_endpoint_with_stub_gateway(tmp_path: Path) -> None:
    client = _app(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # stub gateway may clarify instead of finishing — all are valid bounded ends
    assert body["state"] in (
        "completed",
        "budget_exceeded",
        "failed",
        "needs_clarification",
    )
    assert "answer" in body
    assert body["contains_sql"] is False
    assert "compiled_sql" not in r.text


def test_ask_requires_csrf(tmp_path: Path) -> None:
    client = _app(tmp_path)
    client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    r = client.post("/api/analysis/ask", json={"question": "你好"})
    assert r.status_code in (403, 401, 422)


def test_default_catalog_path_resolves_to_real_file() -> None:
    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.api.analysis import _default_catalog_path

    path = _default_catalog_path()
    assert path.is_file(), path
    catalog = load_catalog(path)
    assert "M01" in catalog.metric_ids


def _login_ops(client: TestClient) -> str:
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    return login.json()["csrf_token"]


def _seed_model_key(client: TestClient) -> None:
    """Seed a runtime-config key + an instantly-refusing base_url so the real
    gateway path is distinguishable offline (connection refused, no hangs)."""
    rc = client.app.state.runtime_config
    rc.set("model.api_key", "sk-signoff-test", updated_by="test")
    rc.set("model.base_url", "http://127.0.0.1:1/v1", updated_by="test")


def test_tool_summaries_maps_graph_observations() -> None:
    """D-01 regression (2026-10-23 UI sign-off): the graph emits tool events
    under ``observations`` (there is no ``tool_pairs`` key anywhere); the old
    dead branch guarded on ``tool_pairs`` and always returned []."""
    from aiyykf.api.analysis import _tool_summaries

    final = {
        "observations": [
            {
                "call_id": "c1",
                "tool": "query_metrics",
                "status": "ok",
                "summary": "M01=30000",
                "error_code": None,
            },
            {
                "call_id": "c2",
                "tool": "list_metrics",
                "status": "rejected",
                "summary": "budget",
                "error_code": "BUDGET_EXCEEDED",
            },
        ]
    }
    assert _tool_summaries(final) == [
        {"tool": "query_metrics", "status": "ok", "summary": "M01=30000"},
        {"tool": "list_metrics", "status": "rejected", "summary": "budget"},
    ]
    assert _tool_summaries({}) == []
    assert _tool_summaries({"observations": []}) == []


def test_ask_explicit_false_forces_stub_even_with_configured_key(
    tmp_path: Path,
) -> None:
    """D-02 regression (2026-10-23): use_real_model=False must be honored as an
    explicit stub request instead of being silently ignored."""
    with _app(tmp_path) as client:
        csrf = _login_ops(client)
        _seed_model_key(client)
        r = client.post(
            "/api/analysis/ask",
            headers={"X-CSRF-Token": csrf},
            json={"question": "2月支付金额是多少？", "use_real_model": False},
        )
        assert r.status_code == 200, r.text
        assert r.json()["used_stub_model"] is True


def test_ask_omitted_flag_follows_configured_key(tmp_path: Path) -> None:
    """Contract pin: omitting use_real_model follows the resolved admin/env
    config — with a key configured the gateway is real (not stub), keeping the
    admin-panel model configuration effective for existing UI callers."""
    with _app(tmp_path) as client:
        csrf = _login_ops(client)
        _seed_model_key(client)
        r = client.post(
            "/api/analysis/ask",
            headers={"X-CSRF-Token": csrf},
            json={"question": "2月支付金额是多少？"},
        )
        assert r.status_code == 200, r.text
        # key present → real gateway even though the endpoint is offline-refused;
        # the reply error is the graph's bounded handling, not this contract's concern
        assert r.json()["used_stub_model"] is False
