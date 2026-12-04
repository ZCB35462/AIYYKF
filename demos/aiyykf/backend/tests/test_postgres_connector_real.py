"""Optional real PostgreSQL connector verification.

Set AIYYKF_TEST_POSTGRES_DSN to run against a disposable PostgreSQL instance.
"""
from __future__ import annotations

import os

import pytest

from test_semantic_catalog_admin import _app


pytestmark = pytest.mark.skipif(
    not os.environ.get("AIYYKF_TEST_POSTGRES_DSN"),
    reason="AIYYKF_TEST_POSTGRES_DSN is not configured",
)


def _publish_postgres_model(
    client,
    csrf,
    *,
    secret_ref: str = "AIYYKF_TEST_POSTGRES_DSN",
    name: str = "经营分析 PostgreSQL E2E",
) -> str:
    created = client.post(
        "/api/admin/workspace/data-connections",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": name,
            "connector": "postgres",
            "database_name": "retail",
            "schema_name": "analytics",
            "secret_ref": secret_ref,
        },
    )
    assert created.status_code == 201, created.text
    connection_id = created.json()["connection_id"]
    assert client.post(
        f"/api/admin/workspace/data-connections/{connection_id}/test",
        headers={"X-CSRF-Token": csrf},
        json={},
    ).json()["ok"] is True
    discovered = client.post(
        f"/api/admin/workspace/data-connections/{connection_id}/discover",
        headers={"X-CSRF-Token": csrf},
        json={},
    )
    assert discovered.status_code == 200, discovered.text
    catalog = client.get("/api/admin/workspace/semantic-catalog").json()
    switched = client.patch(
        "/api/admin/workspace/semantic-catalog/connection",
        headers={"X-CSRF-Token": csrf},
        json={"connection_id": connection_id, "expected_revision": catalog["revision"]},
    )
    assert switched.status_code == 200, switched.text
    validation = client.get("/api/admin/workspace/semantic-catalog/catalog")
    assert validation.status_code == 200, validation.text
    assert validation.json()["valid"] is True, validation.text
    current = client.get("/api/admin/workspace/semantic-catalog").json()
    published = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": current["revision"]},
    )
    assert published.status_code == 200, published.text
    assert published.json()["runtime_installed"] is True
    return connection_id


def _query_as_demo(client):
    login = client.post("/api/auth/login", json={"username": "demo", "password": "demo"})
    assert login.status_code == 200, login.text
    return client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": login.json()["csrf_token"]},
        json={
            "metric_ids": ["M01", "M02", "M03"],
            "period": {"start": "2026-02-01", "end": "2026-03-01"},
        },
    )


def test_postgres_connect_discover_and_readonly(tmp_path):
    client, csrf = _app(tmp_path)
    created = client.post(
        "/api/admin/workspace/data-connections",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "真实 PostgreSQL",
            "connector": "postgres",
            "database_name": "retail",
            "schema_name": "analytics",
            "secret_ref": "AIYYKF_TEST_POSTGRES_DSN",
        },
    )
    assert created.status_code == 201, created.text
    connection_id = created.json()["connection_id"]
    tested = client.post(
        f"/api/admin/workspace/data-connections/{connection_id}/test",
        headers={"X-CSRF-Token": csrf},
        json={},
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["ok"] is True
    discovered = client.post(
        f"/api/admin/workspace/data-connections/{connection_id}/discover",
        headers={"X-CSRF-Token": csrf},
        json={},
    )
    assert discovered.status_code == 200, discovered.text
    assert discovered.json()["objects"] >= 4
    with client.app.state.account_store._require_conn() as conn:
        names = {r[0] for r in conn.execute(
            "SELECT name FROM data_assets WHERE connection_id=?", (connection_id,)
        )}
    assert {"cash_events", "dm_cash", "dm_inventory"} <= names

    from aiyykf.data.connectors import PostgresConnector
    probe = PostgresConnector(
        secret_ref="AIYYKF_TEST_POSTGRES_DSN", schema_name="analytics"
    ).open_readonly()
    try:
        assert probe.execute("SELECT COUNT(*) FROM analytics.dm_cash").fetchone()[0] >= 1
        with pytest.raises(Exception) as blocked:
            probe.execute("UPDATE analytics.cash_events SET amount_cent = amount_cent")
        assert "read-only" in str(blocked.value).lower()
    finally:
        probe.close()


def test_postgres_restricted_role_cannot_see_physical_tables():
    from aiyykf.data.connectors import PostgresConnector

    if not os.environ.get("AIYYKF_TEST_POSTGRES_READONLY_DSN"):
        pytest.skip("AIYYKF_TEST_POSTGRES_READONLY_DSN is not configured")
    connector = PostgresConnector(
        secret_ref="AIYYKF_TEST_POSTGRES_READONLY_DSN",
        schema_name="analytics",
    )
    discovered = {item["name"] for item in connector.discover()}
    assert {"dm_cash", "dm_inventory", "dim_region"} <= discovered
    assert "cash_events" not in discovered
    assert "inventory_events" not in discovered

    probe = connector.open_readonly()
    try:
        with pytest.raises(Exception) as blocked:
            probe.execute("SELECT * FROM analytics.cash_events")
        assert "permission denied" in str(blocked.value).lower()
    finally:
        probe.close()


def test_restricted_postgres_keeps_two_scope_grants_separate(tmp_path):
    import json
    import psycopg

    if not os.environ.get("AIYYKF_TEST_POSTGRES_READONLY_DSN"):
        pytest.skip("AIYYKF_TEST_POSTGRES_READONLY_DSN is not configured")
    with psycopg.connect(os.environ["AIYYKF_TEST_POSTGRES_DSN"]) as db:
        db.execute("INSERT INTO analytics.dim_region VALUES ('CN-EAST','East'),('CN-WEST','West') ON CONFLICT DO NOTHING")
        for event_id, amount, region, channel in (
            ("scope-east-yes", 100, "CN-EAST", "online"),
            ("scope-east-no", 1000, "CN-EAST", "offline"),
            ("scope-west-no", 10000, "CN-WEST", "online"),
            ("scope-west-yes", 200, "CN-WEST", "offline"),
        ):
            db.execute("INSERT INTO analytics.cash_events(event_id,event_type,amount_cent,source_ref,"
                       "occurred_at,region_code,channel) VALUES (%s,'payment',%s,%s,'2026-02-02',%s,%s)",
                       (event_id, amount, event_id, region, channel))
    try:
        client, csrf = _app(tmp_path)
        _publish_postgres_model(client, csrf, secret_ref="AIYYKF_TEST_POSTGRES_READONLY_DSN")
        catalog = client.get("/api/admin/workspace/semantic-catalog").json()
        saved = client.patch("/api/admin/workspace/semantic-catalog/scope-rules",
            headers={"X-CSRF-Token": csrf}, json={
                "expected_revision": catalog["revision"],
                "rules": [
                    {"scope_value": "east-online", "field_key": "region", "field_value": "CN-EAST"},
                    {"scope_value": "east-online", "field_key": "channel", "field_value": "online"},
                    {"scope_value": "west-offline", "field_key": "region", "field_value": "CN-WEST"},
                    {"scope_value": "west-offline", "field_key": "channel", "field_value": "offline"},
                ],
            })
        assert saved.status_code == 200, saved.text
        published = client.post("/api/admin/workspace/semantic-catalog/publish",
            headers={"X-CSRF-Token": csrf}, json={"expected_revision": saved.json()["revision"]})
        assert published.status_code == 200, published.text
        conn = client.app.state.account_store._require_conn()
        conn.execute("UPDATE accounts SET data_scopes='east-online,west-offline' WHERE user_id='ops_east'")
        conn.commit()
        login = client.post("/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"})
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}
        spec = {"metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}}
        result = client.post("/api/analysis/query", headers=headers, json=spec)
        assert result.status_code == 200, result.text
        assert result.json()["totals"]["M01"] == 300
        reply = client.post("/mcp", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "query_metrics", "arguments": spec},
        }).json()
        assert not reply["result"].get("isError"), reply
        assert json.loads(reply["result"]["content"][0]["text"])["totals"]["M01"] == 300
    finally:
        with psycopg.connect(os.environ["AIYYKF_TEST_POSTGRES_DSN"]) as db:
            db.execute("DELETE FROM analytics.cash_events WHERE event_id LIKE 'scope-%'")
            db.execute("DELETE FROM analytics.dim_region WHERE region_code IN ('CN-EAST','CN-WEST')")


def test_postgres_model_publishes_and_serves_analysis(tmp_path):
    """Create connection → discover → switch model → publish → real query.

    The expected totals are computed independently from the fixture rows:
    M01 = 10000 + 5000 (test- prefixed row excluded), M02 = 2000, M03 = 13000.
    """
    client, csrf = _app(tmp_path)
    _publish_postgres_model(client, csrf)
    query = _query_as_demo(client)
    assert query.status_code == 200, query.text
    body = query.json()
    cents = {k["metric_id"]: k["value_cents"] for k in body["kpis"]}
    assert cents == {"M01": 15000, "M02": 2000, "M03": 13000}
    assert body["result_evidence"]["data_cutoff"] is None


def test_postgres_model_serves_under_restricted_readonly_role(tmp_path):
    if not os.environ.get("AIYYKF_TEST_POSTGRES_READONLY_DSN"):
        pytest.skip("AIYYKF_TEST_POSTGRES_READONLY_DSN is not configured")
    client, csrf = _app(tmp_path)
    _publish_postgres_model(
        client,
        csrf,
        secret_ref="AIYYKF_TEST_POSTGRES_READONLY_DSN",
        name="受限只读 PostgreSQL",
    )
    query = _query_as_demo(client)
    assert query.status_code == 200, query.text
    cents = {k["metric_id"]: k["value_cents"] for k in query.json()["kpis"]}
    assert cents == {"M01": 15000, "M02": 2000, "M03": 13000}


def test_postgres_watermark_feeds_context_and_query_evidence(tmp_path):
    client, csrf = _app(tmp_path)
    connection_id = _publish_postgres_model(client, csrf)
    catalog = client.get("/api/admin/workspace/semantic-catalog").json()
    connection = catalog["connection"]
    saved = client.patch(
        f"/api/admin/workspace/data-connections/{connection_id}/watermark",
        headers={"X-CSRF-Token": csrf},
        json={
            "view": "dm_cash",
            "column": "occurred_at",
            "expected_revision": connection["revision"],
        },
    )
    assert saved.status_code == 200, saved.text

    query = _query_as_demo(client)
    assert query.status_code == 200, query.text
    assert query.json()["result_evidence"]["data_cutoff"] == "2026-02-04T12:00:00"
    context = client.get("/api/analysis/context")
    assert context.status_code == 200, context.text
    assert context.json()["data_cutoff"] == "2026-02-04T12:00:00"

    admin = client.post(
        "/api/auth/login",
        json={"username": "permission_admin", "password": "demo-admin"},
    )
    assert admin.status_code == 200, admin.text
    admin_csrf = admin.json()["csrf_token"]
    current = client.get("/api/admin/workspace/semantic-catalog").json()
    cleared = client.patch(
        f"/api/admin/workspace/data-connections/{connection_id}/watermark",
        headers={"X-CSRF-Token": admin_csrf},
        json={
            "view": None,
            "column": None,
            "expected_revision": current["connection"]["revision"],
        },
    )
    assert cleared.status_code == 200, cleared.text
    assert _query_as_demo(client).json()["result_evidence"]["data_cutoff"] is None


def test_postgres_rejects_physical_table_and_unselected_column(tmp_path):
    client, csrf = _app(tmp_path)
    _publish_postgres_model(client, csrf)
    catalog = client.get("/api/admin/workspace/semantic-catalog").json()
    physical = client.patch(
        "/api/admin/workspace/semantic-catalog/fields/M01",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_revision": catalog["revision"],
            "definition": {
                "operator": "sum",
                "source_view": "cash_events",
                "source_column": "amount_cent",
                "unit": "cent",
                "supported_dimensions": ["date", "region", "channel"],
                "event_types": ["payment"],
            },
        },
    )
    assert physical.status_code == 409, physical.text
    assert physical.json()["error"]["code"] == "INVALID_DEFINITION"

    hidden = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash/columns/amount_cent",
        headers={"X-CSRF-Token": csrf},
        json={"exposed": False, "expected_revision": catalog["revision"]},
    )
    assert hidden.status_code == 200, hidden.text
    invalid = client.get("/api/admin/workspace/semantic-catalog/catalog")
    assert invalid.json()["valid"] is False
    assert invalid.json()["errors"][0]["code"] == "COLUMN_NOT_EXPOSED"


def test_postgres_view_definition_drift_blocks_queries(tmp_path):
    psycopg = pytest.importorskip("psycopg")
    client, csrf = _app(tmp_path)
    _publish_postgres_model(client, csrf)
    healthy = client.get("/api/admin/workspace/semantic-catalog/source-check")
    assert healthy.status_code == 200, healthy.text
    assert healthy.json()["ok"] is True
    assert _query_as_demo(client).status_code == 200

    conn = psycopg.connect(os.environ["AIYYKF_TEST_POSTGRES_DSN"])
    original = conn.execute(
        "SELECT pg_get_viewdef('analytics.dm_cash'::regclass, true)"
    ).fetchone()[0]
    try:
        conn.execute(
            """
            CREATE OR REPLACE VIEW analytics.dm_cash AS
            SELECT event_id, event_type, amount_cent, source_ref,
                   occurred_at::date AS business_date, occurred_at, region_code,
                   channel, branch_code, store_code, sku_code,
                   to_char(occurred_at, 'YYYY-MM') AS attributed_period,
                   occurred_at::date AS attributed_date
            FROM analytics.cash_events
            WHERE amount_cent <> 9999
            """
        )
        conn.commit()
        admin = client.post(
            "/api/auth/login",
            json={"username": "permission_admin", "password": "demo-admin"},
        )
        assert admin.status_code == 200, admin.text
        drift = client.get("/api/admin/workspace/semantic-catalog/source-check")
        assert drift.status_code == 200, drift.text
        assert drift.json()["ok"] is False
        assert drift.json()["changed"] == ["dm_cash"]
        blocked = _query_as_demo(client)
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["error"]["code"] == "DM_VIEW_DRIFT"
    finally:
        conn.execute(f"CREATE OR REPLACE VIEW analytics.dm_cash AS {original}")
        conn.commit()
        conn.close()
