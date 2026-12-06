"""P1 semantic-catalog control plane for the built-in SQLite connection."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.data.dm_views import create_dm_views
from aiyykf.main import create_app


def view(client: TestClient) -> dict:
    response = client.get("/api/admin/workspace/semantic-catalog")
    assert response.status_code == 200, response.text
    return response.json()


def _app(tmp_path: Path) -> tuple[TestClient, str]:
    business_db = build_fixture("retail-demo-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    app = create_app(
        Settings.for_test(tmp_path, dependencies_ready=True),
        account_store=store,
    )
    app.state.business_db_path = business_db
    app.state.dataset_id = "retail-demo-v1"
    client = TestClient(app)
    login = client.post(
        "/api/auth/login",
        json={"username": "permission_admin", "password": "demo-admin"},
    )
    assert login.status_code == 200, login.text
    return client, login.json()["csrf_token"]


def test_semantic_catalog_exposes_connection_assets_and_fields(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)

    response = client.get(
        "/api/admin/workspace/semantic-catalog",
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["connection"]["connector"] == "sqlite"
    assert body["connection"]["status"] == "connected"
    assert body["connection"]["database_name"] == "retail-demo-v1"
    assets = {item["name"]: item for item in body["assets"]}
    assert assets["dm_cash"]["object_type"] == "view"
    assert assets["dm_cash"]["exposed"] is True
    assert assets["dm_cash"]["display_name"] == "现金事件宽视图"
    assert assets["dm_cash_daily"]["object_type"] == "view"
    assert assets["dm_cash_daily"]["display_name"] == "现金日聚合视图"
    amount = next(
        column for column in assets["dm_cash"]["columns"]
        if column["name"] == "amount_cent"
    )
    assert amount["display_name"] == "金额（分）"
    assert amount["description"]
    assert "cash_events" in assets
    assert assets["cash_events"]["object_type"] == "table"
    assert assets["cash_events"]["exposed"] is False
    for asset in body["assets"]:
        for column in asset["columns"]:
            assert any(
                column[key]
                for key in (
                    "display_name_annotated",
                    "description_annotated",
                    "physical_comment_annotated",
                )
            ), f"{asset['name']}.{column['name']} is not annotated"
    assert {field["field_key"] for field in body["semantic_model"]["fields"]} >= {
        "M01",
        "M02",
        "M03",
        "date",
        "region",
        "channel",
    }
    assert body["semantic_model"]["validation"]["valid"] is True
    assert body["release"] is None


def test_catalog_marks_real_annotations_and_exposes_effective_watermark(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    body = view(client)
    assets = {item["name"]: item for item in body["assets"]}
    attributed = next(
        column for column in assets["dm_cash_daily"]["columns"]
        if column["name"] == "attributed_date"
    )
    assert attributed["display_name"] == "归属日期"
    assert attributed["display_name_annotated"] is True
    assert attributed["description_annotated"] is True

    with sqlite3.connect(client.app.state.account_store._db_path) as conn:
        conn.execute(
            """
            UPDATE data_columns
            SET display_name='', description='', physical_comment=''
            WHERE asset_id='local-demo:dm_cash_daily' AND column_name='attributed_period'
            """
        )
        conn.commit()

    body = view(client)
    assets = {item["name"]: item for item in body["assets"]}
    fallback = next(
        column for column in assets["dm_cash_daily"]["columns"]
        if column["name"] == "attributed_period"
    )
    assert fallback["display_name"] == "attributed_period"
    assert fallback["display_name_annotated"] is False
    assert fallback["description_annotated"] is False
    assert body["semantic_model"]["validation"]["valid"] is False
    assert "dm_cash_daily.attributed_period" in body["semantic_model"]["validation"]["errors"][0]["message"]

    body = view(client)
    configured = client.patch(
        "/api/admin/workspace/data-connections/local-demo/watermark",
        headers={"X-CSRF-Token": csrf},
        json={
            "view": "dm_cash_daily",
            "column": "business_date",
            "expected_revision": body["connection"]["revision"],
        },
    )
    assert configured.status_code == 200, configured.text
    body = view(client)
    active = next(
        item for item in body["connections"]
        if item["connection_id"] == body["connection"]["connection_id"]
    )
    assert active["watermark_value"] == body["connection"]["watermark_value"]
    assert active["watermark_value"]
    assert active["watermark_checked_at"]


def test_discover_is_idempotent_and_reports_counts(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    url = "/api/admin/workspace/data-connections/local-demo/discover"

    first = client.post(url, headers={"X-CSRF-Token": csrf}, json={})
    second = client.post(url, headers={"X-CSRF-Token": csrf}, json={})

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["objects"] == second.json()["objects"]
    assert first.json()["columns"] == second.json()["columns"]
    assert first.json()["objects"] >= 6


def test_curated_metadata_can_be_edited_for_assets_and_columns(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = view(client)
    updated = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash_daily",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": "现金日汇总",
            "description": "按日汇总的现金经营数据",
            "grain": "日 × 区域 × 渠道",
            "expected_revision": catalog["revision"],
        },
    )
    assert updated.status_code == 200, updated.text

    catalog = view(client)
    column = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash_daily/columns/payment_amount_cent",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": "支付金额",
            "description": "成功支付金额，单位分",
            "semantic_role": "measure",
            "unit": "cent",
            "expected_revision": catalog["revision"],
        },
    )
    assert column.status_code == 200, column.text

    catalog = view(client)
    raw = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/cash_events",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": "现金事件技术宽表",
            "description": "仅技术查看，Agent 不直接查询",
            "expected_revision": catalog["revision"],
        },
    )
    assert raw.status_code == 200, raw.text

    assets = {asset["name"]: asset for asset in view(client)["assets"]}
    assert assets["dm_cash_daily"]["display_name"] == "现金日汇总"
    assert assets["dm_cash_daily"]["grain"] == "日 × 区域 × 渠道"
    amount = next(
        item for item in assets["dm_cash_daily"]["columns"]
        if item["name"] == "payment_amount_cent"
    )
    assert amount["display_name"] == "支付金额"
    assert amount["semantic_role"] == "measure"
    assert assets["cash_events"]["display_name"] == "现金事件技术宽表"


def test_source_check_reports_the_published_dm_views(tmp_path: Path) -> None:
    client, _csrf = _app(tmp_path)
    response = client.get("/api/admin/workspace/semantic-catalog/source-check")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["connector"] == "sqlite"
    assert {item["name"] for item in body["objects"]} == {"dm_cash"}
    assert body["objects"][0]["status"] == "ok"
    assert view(client)["source_check"]["ok"] is True
    assert view(client)["health"]["summary"]["connections"] >= 1
    assert view(client)["health"]["summary"]["issues"] == 0
    assert view(client)["health"]["scheduler_interval_seconds"] == 0


def test_source_drift_creates_assignable_health_issue(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    view(client)
    business_db = client.app.state.business_db_path
    with sqlite3.connect(business_db) as conn:
        conn.execute("DROP VIEW dm_cash")
        conn.commit()

    drift = client.get("/api/admin/workspace/semantic-catalog/source-check")
    assert drift.status_code == 200, drift.text
    assert drift.json()["ok"] is False
    health = client.get("/api/admin/workspace/semantic-catalog").json()["health"]
    issue = next(item for item in health["issues"] if item["kind"] == "source_drift")
    assert issue["status"] == "open"
    assert issue["events"][0]["action"] == "opened"
    with sqlite3.connect(client.app.state.account_store._db_path) as conn:
        conn.execute(
            "UPDATE data_health_issues SET opened_at=datetime('now','-3 days') WHERE issue_id=?",
            (issue["issue_id"],),
        )
        conn.commit()
    health = client.get("/api/admin/workspace/semantic-catalog").json()["health"]
    issue = next(item for item in health["issues"] if item["kind"] == "source_drift")
    assert issue["overdue"] is True
    assert issue["escalated"] is True
    assert issue["priority"] == "high"

    policy = client.patch(
        "/api/admin/workspace/semantic-catalog/health-policy",
        headers={"X-CSRF-Token": csrf},
        json={
            "overdue_hours": 1,
            "escalation_hours": 2,
            "notification_channel": "in_app",
        },
    )
    assert policy.status_code == 200, policy.text
    health = client.get("/api/admin/workspace/semantic-catalog").json()["health"]
    assert health["policy"]["overdue_hours"] == 1
    assert health["policy"]["escalation_hours"] == 2
    invalid_policy = client.patch(
        "/api/admin/workspace/semantic-catalog/health-policy",
        headers={"X-CSRF-Token": csrf},
        json={
            "overdue_hours": 4,
            "escalation_hours": 3,
            "notification_channel": "in_app",
        },
    )
    assert invalid_policy.status_code == 409, invalid_policy.text
    assert invalid_policy.json()["error"]["code"] == "INVALID_HEALTH_POLICY"

    acknowledged = client.patch(
        f"/api/admin/workspace/semantic-catalog/health-issues/{issue['issue_id']}",
        headers={"X-CSRF-Token": csrf},
        json={"status": "acknowledged"},
    )
    assert acknowledged.status_code == 200, acknowledged.text
    health = client.get("/api/admin/workspace/semantic-catalog").json()["health"]
    issue = next(item for item in health["issues"] if item["kind"] == "source_drift")
    assert issue["status"] == "acknowledged"
    assert issue["assignee"] == "permission_admin"
    assert issue["events"][0]["action"] == "acknowledged"
    assert issue["events"][0]["actor"] == "permission_admin"

    with sqlite3.connect(business_db) as conn:
        create_dm_views(conn)
    healthy = client.get("/api/admin/workspace/semantic-catalog/source-check")
    assert healthy.status_code == 200, healthy.text
    assert healthy.json()["ok"] is True
    assert client.get("/api/admin/workspace/semantic-catalog").json()["health"]["issues"] == []
    with sqlite3.connect(client.app.state.account_store._db_path) as conn:
        actions = {
            row[0]
            for row in conn.execute(
                "SELECT action FROM data_health_issue_events WHERE issue_id=?",
                (issue["issue_id"],),
            )
        }
    assert {"opened", "acknowledged", "resolved"} <= actions


def test_watermark_can_be_configured_and_cleared(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = view(client)
    connection = catalog["connection"]

    saved = client.patch(
        f"/api/admin/workspace/data-connections/{connection['connection_id']}/watermark",
        headers={"X-CSRF-Token": csrf},
        json={
            "view": "dm_cash",
            "column": "attributed_date",
            "expected_revision": connection["revision"],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["watermark"] == {
        "view": "dm_cash",
        "column": "attributed_date",
    }
    assert view(client)["connection"]["watermark"] == {
        "view": "dm_cash",
        "column": "attributed_date",
    }
    assert view(client)["connection"]["watermark_value"] == "2026-02-27"
    assert view(client)["semantic_model"]["freshness"]["view"] == "dm_cash"
    assert view(client)["semantic_model"]["freshness"]["value"] == "2026-02-27"

    cleared = client.patch(
        f"/api/admin/workspace/data-connections/{connection['connection_id']}/watermark",
        headers={"X-CSRF-Token": csrf},
        json={
            "view": None,
            "column": None,
            "expected_revision": saved.json()["revision"],
        },
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["watermark"] is None
    assert view(client)["connection"]["watermark"] is None


def test_scope_field_can_be_selected_from_enabled_dimensions(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = view(client)
    changed = client.patch(
        "/api/admin/workspace/semantic-catalog/scope",
        headers={"X-CSRF-Token": csrf},
        json={"field_key": "channel", "expected_revision": catalog["revision"]},
    )
    assert changed.status_code == 200, changed.text
    after = view(client)
    assert after["semantic_model"]["scope_field"] == "channel"
    assert after["semantic_model"]["scope_column"] == "channel"
    assert after["semantic_model"]["validation"]["valid"] is True

    rejected = client.patch(
        "/api/admin/workspace/semantic-catalog/scope",
        headers={"X-CSRF-Token": csrf},
        json={"field_key": "not-a-dimension", "expected_revision": after["revision"]},
    )
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error"]["code"] == "SCOPE_FIELD_INVALID"


def test_scope_rules_map_one_account_scope_to_multiple_dimensions(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = view(client)
    saved = client.patch(
        "/api/admin/workspace/semantic-catalog/scope-rules",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_revision": catalog["revision"],
            "rules": [
                {"scope_value": "CN-EAST", "field_key": "channel", "field_value": "online"},
                {"scope_value": "CN-EAST", "field_key": "region", "field_value": "CN-EAST"},
            ],
        },
    )
    assert saved.status_code == 200, saved.text
    after = view(client)
    assert {(rule["field_key"], rule["field_value"]) for rule in after["semantic_model"]["scope_rules"]} == {
        ("channel", "online"),
        ("region", "CN-EAST"),
    }
    assert after["semantic_model"]["validation"]["valid"] is True

    invalid = client.patch(
        "/api/admin/workspace/semantic-catalog/scope-rules",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_revision": after["revision"],
            "rules": [
                {"scope_value": "CN-EAST", "field_key": "unknown", "field_value": "X"},
            ],
        },
    )
    assert invalid.status_code == 409, invalid.text
    assert invalid.json()["error"]["code"] == "INVALID_SCOPE_RULE"


def test_release_impact_and_rollback_restore_previous_snapshot(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = view(client)
    first = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": catalog["revision"]},
    )
    assert first.status_code == 200, first.text
    first_release = first.json()["release"]

    catalog = view(client)
    changed = client.patch(
        "/api/admin/workspace/semantic-catalog/fields/M01",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": "支付成功金额（新版）",
            "expected_revision": catalog["revision"],
        },
    )
    assert changed.status_code == 200, changed.text

    impact = client.get("/api/admin/workspace/semantic-catalog/release-impact")
    assert impact.status_code == 200, impact.text
    body = impact.json()
    assert body["draft_valid"] is True
    assert "M01" in body["diff"]["metrics_changed"]
    assert body["impacted_sessions"] == 0

    catalog = view(client)
    second = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": catalog["revision"]},
    )
    assert second.status_code == 200, second.text
    assert second.json()["release"]["fingerprint"] != first_release["fingerprint"]

    catalog = view(client)
    rolled = client.post(
        "/api/admin/workspace/semantic-catalog/rollback",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": catalog["revision"]},
    )
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["release"]["fingerprint"] == first_release["fingerprint"]
    after = view(client)
    assert after["release"]["fingerprint"] == first_release["fingerprint"]
    assert after["release"]["previous_release_id"] is None


def test_connection_impact_protects_builtin_and_manages_unused_external(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    builtin = view(client)["connection"]
    protected = client.get(
        f"/api/admin/workspace/data-connections/{builtin['connection_id']}/impact"
    )
    assert protected.status_code == 200, protected.text
    assert protected.json()["protected"] is True
    assert protected.json()["can_delete"] is False

    created = client.post(
        "/api/admin/workspace/data-connections",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "未使用的 PostgreSQL",
            "connector": "postgres",
            "database_name": "retail",
            "schema_name": "analytics",
            "secret_ref": "AIYYKF_MISSING_TEST_DSN",
        },
    )
    assert created.status_code == 201, created.text
    connection_id = created.json()["connection_id"]
    impact = client.get(
        f"/api/admin/workspace/data-connections/{connection_id}/impact"
    ).json()
    assert impact["can_disable"] is True
    assert impact["can_delete"] is True

    disabled = client.patch(
        f"/api/admin/workspace/data-connections/{connection_id}/enabled",
        headers={"X-CSRF-Token": csrf},
        json={"enabled": False, "expected_revision": impact["revision"]},
    )
    assert disabled.status_code == 200, disabled.text
    enabled = client.patch(
        f"/api/admin/workspace/data-connections/{connection_id}/enabled",
        headers={"X-CSRF-Token": csrf},
        json={"enabled": True, "expected_revision": disabled.json()["revision"]},
    )
    assert enabled.status_code == 200, enabled.text

    removed = client.delete(
        f"/api/admin/workspace/data-connections/{connection_id}"
        f"?expected_revision={enabled.json()['revision']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert removed.status_code == 200, removed.text
    assert connection_id not in {
        item["connection_id"] for item in view(client)["connections"]
    }


def test_mysql_and_doris_connections_can_be_registered(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    for connector in ("mysql", "doris"):
        created = client.post(
            "/api/admin/workspace/data-connections",
            headers={"X-CSRF-Token": csrf},
            json={
                "name": f"未配置的 {connector}",
                "connector": connector,
                "database_name": "retail",
                "schema_name": "retail",
                "secret_ref": f"AIYYKF_TEST_{connector.upper()}_DSN",
            },
        )
        assert created.status_code == 201, created.text
        assert created.json()["connector"] == connector
        assert created.json()["status"] == "untested"


def test_sensitive_column_cannot_be_exposed(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = view(client)
    marked = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash/columns/amount_cent/sensitivity",
        headers={"X-CSRF-Token": csrf},
        json={"level": 2, "expected_revision": catalog["revision"]},
    )
    assert marked.status_code == 200, marked.text
    catalog = view(client)
    column = next(
        item for item in next(
            asset for asset in catalog["assets"] if asset["name"] == "dm_cash"
        )["columns"] if item["name"] == "amount_cent"
    )
    assert column["pii_level"] == 2
    assert column["exposed"] is False
    exposed = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash/columns/amount_cent",
        headers={"X-CSRF-Token": csrf},
        json={"exposed": True, "expected_revision": catalog["revision"]},
    )
    assert exposed.status_code == 409, exposed.text
    assert exposed.json()["error"]["code"] == "SENSITIVE_COLUMN"
    assert catalog["semantic_model"]["validation"]["valid"] is False

    reset = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash/columns/amount_cent/sensitivity",
        headers={"X-CSRF-Token": csrf},
        json={"level": 0, "expected_revision": catalog["revision"]},
    )
    assert reset.status_code == 200, reset.text
    catalog = view(client)
    restored = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash/columns/amount_cent",
        headers={"X-CSRF-Token": csrf},
        json={"exposed": True, "expected_revision": catalog["revision"]},
    )
    assert restored.status_code == 200, restored.text
    assert view(client)["semantic_model"]["validation"]["valid"] is True

    catalog = view(client)
    published = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": catalog["revision"]},
    )
    assert published.status_code == 200, published.text
    in_use = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash/columns/amount_cent/sensitivity",
        headers={"X-CSRF-Token": csrf},
        json={"level": 1, "expected_revision": catalog["revision"]},
    )
    assert in_use.status_code == 409, in_use.text
    assert in_use.json()["error"]["code"] == "SENSITIVE_COLUMN_IN_USE"


def test_sensitive_open_record_is_masked_after_publication(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = view(client)
    marked = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash/columns/occurred_at/sensitivity",
        headers={"X-CSRF-Token": csrf},
        json={"level": 1, "masking": True, "expected_revision": catalog["revision"]},
    )
    assert marked.status_code == 200, marked.text
    published = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": view(client)["revision"]},
    )
    assert published.status_code == 200, published.text
    login = client.post("/api/auth/login", json={"username": "demo", "password": "demo"})
    assert login.status_code == 200, login.text
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        event_id = conn.execute("SELECT event_id FROM dm_cash LIMIT 1").fetchone()[0]
    snapshot = client.app.state.semantic_catalog_store.active_snapshot()[1]
    from aiyykf.analysis.catalog import ACTIVE_MASKED_COLUMNS, ACTIVE_QUERY_CATALOG
    from aiyykf.analysis.compare import _fetch_records
    from aiyykf.core.contracts import RequestContext
    from aiyykf.core.settings import Budget

    token = ACTIVE_QUERY_CATALOG.set(snapshot["catalog"])
    mask_token = ACTIVE_MASKED_COLUMNS.set(snapshot.get("masked_columns") or {})
    try:
        rows = _fetch_records(
            client.app.state.business_db_path,
            [event_id],
            ctx=RequestContext(
                identity=client.app.state.account_store.identity_for_session(client.cookies["session"]),
                trace_id="mask-test",
                budget=Budget(),
            ),
        )
    finally:
        ACTIVE_QUERY_CATALOG.reset(token)
        ACTIVE_MASKED_COLUMNS.reset(mask_token)
    assert rows[0]["occurred_at"] == "***"


def test_postgres_connection_is_stored_without_exposing_secret_reference(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    response = client.post(
        "/api/admin/workspace/data-connections",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "经营分析 PostgreSQL",
            "connector": "postgres",
            "database_name": "retail",
            "schema_name": "analytics",
            "secret_ref": "AIYYKF_TEST_POSTGRES_DSN",
            "sslmode": "require",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["secret_configured"] is True
    assert "secret_ref" not in body
    assert "postgresql://" not in response.text
    connections = view(client)["connections"]
    assert any(
        c["connector"] == "postgres"
        and c["database_name"] == "retail"
        and c["sslmode"] == "require"
        for c in connections
    )


def test_postgres_connection_test_reports_missing_secret_without_crashing(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    created = client.post(
        "/api/admin/workspace/data-connections",
        headers={"X-CSRF-Token": csrf},
        json={
            "name": "缺少密钥的 PostgreSQL",
            "connector": "postgres",
            "database_name": "retail",
            "schema_name": "analytics",
            "secret_ref": "AIYYKF_MISSING_TEST_DSN",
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
    body = tested.json()
    assert body["ok"] is False
    assert "密钥引用" in body["error"]
    connections = {c["connection_id"]: c for c in view(client)["connections"]}
    assert connections[connection_id]["status"] == "error"
    assert "secret_ref" not in connections[connection_id]


def test_agent_data_scope_only_accepts_dm_views(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    disabled = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_inventory",
        headers={"X-CSRF-Token": csrf},
        json={"exposed": False, "expected_revision": view(client)["revision"]},
    )
    rejected = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/cash_events",
        headers={"X-CSRF-Token": csrf},
        json={"exposed": True, "expected_revision": view(client)["revision"]},
    )

    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["exposed"] is False
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error"]["code"] == "NON_DM_SOURCE"


def test_asset_scope_rejects_stale_revision(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = view(client)
    first = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_inventory",
        headers={"X-CSRF-Token": csrf},
        json={"exposed": False, "expected_revision": catalog["revision"]},
    )
    stale = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_inventory",
        headers={"X-CSRF-Token": csrf},
        json={"exposed": True, "expected_revision": catalog["revision"]},
    )
    assert first.status_code == 200, first.text
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "REVISION_MISMATCH"


def test_publish_rejects_disabled_source_view(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = client.get(
        "/api/admin/workspace/semantic-catalog",
        headers={"X-CSRF-Token": csrf},
    ).json()
    disabled = client.patch(
        "/api/admin/workspace/semantic-catalog/assets/dm_cash",
        headers={"X-CSRF-Token": csrf},
        json={"exposed": False, "expected_revision": catalog["revision"]},
    )
    assert disabled.status_code == 200, disabled.text

    published = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": view(client)["revision"]},
    )

    assert published.status_code == 409, published.text
    assert published.json()["error"]["code"] == "SEMANTIC_VALIDATION_FAILED"


def test_publish_rejects_duplicate_business_names(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = client.get(
        "/api/admin/workspace/semantic-catalog",
        headers={"X-CSRF-Token": csrf},
    ).json()
    changed = client.patch(
        "/api/admin/workspace/semantic-catalog/fields/M02",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": "支付成功金额",
            "expected_revision": catalog["revision"],
        },
    )
    assert changed.status_code == 200, changed.text

    published = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": changed.json()["revision"]},
    )

    assert published.status_code == 409, published.text
    assert published.json()["error"]["code"] == "SEMANTIC_VALIDATION_FAILED"


def test_semantic_field_update_rejects_stale_revision(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = client.get(
        "/api/admin/workspace/semantic-catalog",
        headers={"X-CSRF-Token": csrf},
    ).json()
    first = client.patch(
        "/api/admin/workspace/semantic-catalog/fields/M01",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": "支付金额",
            "expected_revision": catalog["revision"],
        },
    )
    stale = client.patch(
        "/api/admin/workspace/semantic-catalog/fields/M02",
        headers={"X-CSRF-Token": csrf},
        json={
            "display_name": "退款金额",
            "expected_revision": catalog["revision"],
        },
    )

    assert first.status_code == 200, first.text
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "REVISION_MISMATCH"


def test_release_impact_exposes_dependency_details(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = view(client)
    published = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": catalog["revision"]},
    )
    assert published.status_code == 200, published.text
    impact = client.get("/api/admin/workspace/semantic-catalog/release-impact").json()
    active = impact["active_dependencies"]
    assert active["release"]["release_id"] == impact["active_release_id"]
    assert active["connection"]["connection_id"] == "local-demo"
    assert {view_item["name"] for view_item in active["views"]} == {"dm_cash"}
    assert {metric["metric_id"] for metric in active["metrics"]} == {
        "M01", "M02", "M03", "M04", "M06",
    }
    assert {dimension["field_key"] for dimension in active["dimensions"]} == {
        "branch", "channel", "date", "region", "sku", "store",
    }
    assert active["scope"]["rule_count"] >= 0
    assert impact["recent_releases"][0]["release_id"] == active["release"]["release_id"]
    assert impact["draft_dependencies"]["release"]["state"] == "draft"


def test_publish_installs_the_selected_semantic_model(tmp_path: Path) -> None:
    client, csrf = _app(tmp_path)
    catalog = client.get(
        "/api/admin/workspace/semantic-catalog",
        headers={"X-CSRF-Token": csrf},
    ).json()
    update = client.patch(
        "/api/admin/workspace/semantic-catalog/fields/channel",
        headers={"X-CSRF-Token": csrf},
        json={
            "enabled": False,
            "display_name": "销售渠道",
            "expected_revision": catalog["revision"],
        },
    )
    assert update.status_code == 200, update.text
    updated = update.json()

    published = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": updated["revision"]},
    )

    assert published.status_code == 200, published.text
    body = published.json()
    assert body["release"]["state"] == "active"
    assert body["runtime_installed"] is True
    model = client.app.state.release_service.active_model()
    assert model is not None
    assert "channel" not in model.dimensions
    assert model.metric_bindings["M01"].supported_dimensions == (
        "date", "region", "branch", "store", "sku",
    )
    login = client.post(
        "/api/auth/login",
        json={"username": "demo", "password": "demo"},
    )
    assert login.status_code == 200, login.text
    catalog_view = client.get("/api/analysis/catalog").json()
    assert "channel" not in catalog_view["dimensions"]
    assert {item["metric_id"] for item in catalog_view["metrics"]} == {
        "M01",
        "M02",
        "M03",
        "M04",
        "M06",
    }

    business_db = client.app.state.business_db_path
    client.app.state.account_store.close()
    reopened_store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    reopened = create_app(
        Settings.for_test(tmp_path, dependencies_ready=True),
        account_store=reopened_store,
    )
    reopened.state.business_db_path = business_db
    restored = reopened.state.release_service.active_model()
    assert restored is not None
    assert "channel" not in restored.dimensions


def test_seed_syncs_missing_default_fields_once(tmp_path: Path) -> None:
    client, _csrf = _app(tmp_path)
    store = client.app.state.semantic_catalog_store
    view(client)
    with sqlite3.connect(store.db_path) as conn:
        before = conn.execute(
            "SELECT revision FROM semantic_models ORDER BY created_at LIMIT 1"
        ).fetchone()[0]
        conn.execute("DELETE FROM semantic_fields WHERE field_key='M06'")
        conn.commit()
    store.seed_builtin(
        database_path=client.app.state.business_db_path,
        dataset_id=client.app.state.dataset_id,
    )
    with sqlite3.connect(store.db_path) as conn:
        after = conn.execute(
            "SELECT revision FROM semantic_models ORDER BY created_at LIMIT 1"
        ).fetchone()[0]
        has_m06 = conn.execute(
            "SELECT 1 FROM semantic_fields WHERE field_key='M06'"
        ).fetchone() is not None
    assert has_m06
    assert after == before + 1
    store.seed_builtin(
        database_path=client.app.state.business_db_path,
        dataset_id=client.app.state.dataset_id,
    )
    with sqlite3.connect(store.db_path) as conn:
        assert conn.execute(
            "SELECT revision FROM semantic_models ORDER BY created_at LIMIT 1"
        ).fetchone()[0] == after


def test_semantic_catalog_requires_configuration_permission(tmp_path: Path) -> None:
    business_db = build_fixture("retail-demo-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    app = create_app(
        Settings.for_test(tmp_path, dependencies_ready=True),
        account_store=store,
    )
    app.state.business_db_path = business_db
    app.state.dataset_id = "retail-demo-v1"
    client = TestClient(app)
    login = client.post(
        "/api/auth/login",
        json={"username": "ops_east", "password": "demo-ops-east"},
    )
    csrf = login.json()["csrf_token"]

    response = client.get(
        "/api/admin/workspace/semantic-catalog",
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 403
