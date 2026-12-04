"""Exercise admin drafts through the real HTTP query and export boundaries."""
import json

from test_semantic_catalog_admin import _app


BASE = "/api/admin/workspace/semantic-catalog"


def view(client):
    response = client.get(BASE)
    assert response.status_code == 200, response.text
    return response.json()


def save(client, csrf, key, **changes):
    response = client.patch(f"{BASE}/fields/{key}", headers={"X-CSRF-Token": csrf},
                            json={"expected_revision": view(client)["revision"], **changes})
    assert response.status_code == 200, response.text
    return response.json()


def publish(client, csrf):
    response = client.post(f"{BASE}/publish", headers={"X-CSRF-Token": csrf},
                           json={"expected_revision": view(client)["revision"]})
    assert response.status_code == 200, response.text
    return response.json()


def login_business(client):
    response = client.post("/api/auth/login", json={"username": "demo", "password": "demo"})
    assert response.status_code == 200
    return response.json()["csrf_token"]


def query(client, csrf, mids, **extra):
    return client.post("/api/analysis/query", headers={"X-CSRF-Token": csrf}, json={
        "metric_ids": mids, "period": {"start": "2026-02-01", "end": "2026-03-01"}, **extra})


def test_published_dimension_blocks_direct_query_and_mcp_bypass(tmp_path):
    client, csrf = _app(tmp_path)
    save(client, csrf, "channel", enabled=False)
    publish(client, csrf)
    csrf = login_business(client)
    denied = query(client, csrf, ["M01"], group_by=["channel"])
    assert denied.status_code == 400, denied.text
    assert denied.json()["error"]["code"] == "UNSUPPORTED_DIMENSION"
    denied = query(client, csrf, ["M05"])
    assert denied.status_code == 400, denied.text
    reply = client.post("/mcp", headers={"X-CSRF-Token": csrf}, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "query_metrics", "arguments": {"metric_ids": ["M05"],
                "period": {"start": "2026-02-01", "end": "2026-03-01"}}}}).json()
    assert reply["result"]["isError"] is True, reply


def test_custom_metric_and_dimension_are_executable_only_after_publish(tmp_path):
    client, csrf = _app(tmp_path)
    for definition in [
        {"field_key": "sales_channel", "kind": "dimension", "display_name": "销售途径",
         "source_view": "dm_cash", "source_column": "channel", "type": "string"},
        {"field_key": "M90", "kind": "metric", "display_name": "渠道到账额",
         "source_view": "dm_cash", "source_column": "amount_cent", "operator": "sum",
         "event_types": ["payment"], "unit": "cent", "description": "仅成功支付事件",
         "supported_dimensions": ["sales_channel"], "aliases": ["到账额"]},
    ]:
        response = client.post(f"{BASE}/fields", headers={"X-CSRF-Token": csrf},
            json={"expected_revision": view(client)["revision"], **definition})
        assert response.status_code == 201, response.text
    business_csrf = login_business(client)
    assert query(client, business_csrf, ["M90"]).status_code == 400
    publish(client, business_csrf)
    result = query(client, business_csrf, ["M90"], group_by=["sales_channel"])
    assert result.status_code == 200, result.text
    # Independent source query rather than an implementation-mirroring expected SQL.
    import sqlite3
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        expected = conn.execute("SELECT SUM(amount_cent) FROM cash_events WHERE event_type='payment' "
            "AND occurred_at >= '2026-02-01' AND occurred_at < '2026-03-01'").fetchone()[0]
    body = result.json()
    assert body["totals"]["M90"] == expected, body
    assert len(body["facts"]["rows"]) == 2
    catalog = client.get("/api/analysis/catalog").json()
    assert next(m for m in catalog["metrics"] if m["metric_id"] == "M90")["name"] == "渠道到账额"


def test_default_model_publishes_controlled_m06_ratio(tmp_path):
    client, csrf = _app(tmp_path)
    publish(client, csrf)
    csrf = login_business(client)
    result = query(client, csrf, ["M06"])
    assert result.status_code == 200, result.text
    body = result.json()
    import sqlite3
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        payment = conn.execute(
            "SELECT COALESCE(SUM(amount_cent),0) FROM cash_events "
            "WHERE event_type='payment' AND occurred_at >= '2026-02-01' "
            "AND occurred_at < '2026-03-01' AND source_ref NOT LIKE 'test-%'"
        ).fetchone()[0]
        orders = conn.execute(
            "SELECT COUNT(DISTINCT source_ref) FROM cash_events "
            "WHERE event_type='payment' AND occurred_at >= '2026-02-01' "
            "AND occurred_at < '2026-03-01' AND source_ref NOT LIKE 'test-%'"
        ).fetchone()[0]
    expected = int(payment) // int(orders) if orders else None
    assert body["totals"]["M06"] == expected


def test_hidden_required_column_blocks_publication_and_draft_does_not_revoke_active(tmp_path):
    client, csrf = _app(tmp_path)
    publish(client, csrf)
    response = client.patch(f"{BASE}/assets/dm_cash/columns/amount_cent",
        headers={"X-CSRF-Token": csrf}, json={"exposed": False, "expected_revision": view(client)["revision"]})
    assert response.status_code == 200, response.text
    response = client.post(f"{BASE}/publish", headers={"X-CSRF-Token": csrf},
        json={"expected_revision": view(client)["revision"]})
    assert response.status_code == 409, response.text
    csrf = login_business(client)
    assert query(client, csrf, ["M01"]).status_code == 200


def test_invalid_compute_definition_cannot_be_saved(tmp_path):
    client, csrf = _app(tmp_path)
    response = client.post(f"{BASE}/fields", headers={"X-CSRF-Token": csrf}, json={
        "expected_revision": view(client)["revision"], "field_key": "M90", "kind": "metric",
        "display_name": "错误金额", "source_view": "cash_events", "source_column": "amount_cent",
        "operator": "sum", "unit": "cent"})
    assert response.status_code in (409, 422), response.text
    assert all(f["field_key"] != "M90" for f in view(client)["semantic_model"]["fields"])


def test_failed_runtime_install_does_not_replace_active_release(tmp_path):
    client, csrf = _app(tmp_path)
    first = publish(client, csrf)
    save(client, csrf, "M01", display_name="新支付金额")
    def fail(**kwargs):
        raise RuntimeError("simulated runtime installation failure")
    store = client.app.state.semantic_catalog_store
    import pytest
    with pytest.raises(RuntimeError):
        store.publish(expected_revision=view(client)["revision"], published_by="test", install_model=fail)
    assert view(client)["release"]["release_id"] == first["release"]["release_id"]


def test_published_dimension_cannot_be_used_as_filter(tmp_path):
    client, csrf = _app(tmp_path)
    save(client, csrf, "channel", enabled=False)
    publish(client, csrf)
    csrf = login_business(client)
    result = query(client, csrf, ["M01"], filters=[{"field": "channel", "op": "eq", "value": "online"}])
    assert result.status_code == 400


def test_old_export_is_blocked_after_semantic_publication(tmp_path):
    client, csrf = _app(tmp_path)
    conn = client.app.state.account_store._require_conn()
    conn.execute("UPDATE accounts SET capabilities=capabilities||',export_analysis' WHERE user_id='demo'")
    conn.commit()
    publish(client, csrf)
    csrf = login_business(client)
    result = query(client, csrf, ["M01"])
    assert result.status_code == 200, result.text
    result_id = result.json()["answer_result_id"]
    save(client, csrf, "M01", display_name="成功到账额")
    publish(client, csrf)
    export = client.post("/api/analysis/export", headers={"X-CSRF-Token": csrf}, json={"result_id": result_id})
    assert export.status_code == 409


def test_custom_count_uses_integer_counts_and_rejects_unknown_dimensions(tmp_path):
    client, csrf = _app(tmp_path)
    definition = {"field_key": "M91", "kind": "metric", "display_name": "支付笔数",
                  "source_view": "dm_cash", "source_column": "event_id", "operator": "count",
                  "event_types": ["payment"], "unit": "count", "supported_dimensions": ["channel"]}
    response = client.post(f"{BASE}/fields", headers={"X-CSRF-Token": csrf}, json={
        "expected_revision": view(client)["revision"], **definition})
    assert response.status_code == 201, response.text
    publish(client, csrf)
    csrf = login_business(client)
    result = query(client, csrf, ["M91"])
    assert result.status_code == 200, result.text
    import sqlite3
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        expected = conn.execute("SELECT COUNT(event_id) FROM cash_events WHERE event_type='payment' "
            "AND occurred_at >= '2026-02-01' AND occurred_at < '2026-03-01' AND source_ref NOT LIKE 'test-%'").fetchone()[0]
    assert result.json()["totals"]["M91"] == expected
    assert query(client, csrf, ["M91"], group_by=["store"]).status_code == 400
    semantic = client.post("/api/analysis/semantic-plan", headers={"X-CSRF-Token": csrf}, json={
        "metric_ids": ["M91"], "period": {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"},
        "dimensions": [], "filters": {}})
    assert semantic.status_code == 200, semantic.text
    assert semantic.json()["totals"]["M91"] == expected
    reply = client.post("/mcp", headers={"X-CSRF-Token": csrf}, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "query_metrics", "arguments": {"metric_ids": ["M91"],
                "period": {"start": "2026-02-01", "end": "2026-03-01"}}}}).json()
    assert reply["result"].get("isError") is not True, reply


def test_connection_failure_remains_visible_until_a_successful_test(tmp_path):
    client, csrf = _app(tmp_path)
    view(client)
    catalog_store = client.app.state.semantic_catalog_store
    assert catalog_store.test_connection('local-demo', database_path=tmp_path/'missing.sqlite')['ok'] is False
    assert view(client)['connection']['status'] == 'error'


def test_structure_sync_removes_deleted_objects_and_blocks_publish(tmp_path):
    client, csrf = _app(tmp_path)
    view(client)
    import sqlite3
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        conn.execute('DROP VIEW dm_cash')
    result = client.post('/api/admin/workspace/data-connections/local-demo/discover',
                         headers={'X-CSRF-Token': csrf}, json={})
    assert result.status_code == 200
    current = view(client)
    assert not any(a['name'] == 'dm_cash' for a in current['assets'])
    assert current['semantic_model']['validation']['valid'] is False


def test_editing_existing_dimension_changes_its_bound_column(tmp_path):
    client, csrf = _app(tmp_path)
    response = client.patch(f"{BASE}/fields/channel", headers={"X-CSRF-Token": csrf}, json={
        "expected_revision": view(client)["revision"],
        "definition": {"source_view": "dm_cash", "source_column": "store_code", "type": "string"},
    })
    assert response.status_code == 200, response.text
    publish(client, csrf)
    csrf = login_business(client)
    result = query(client, csrf, ["M01"], group_by=["channel"])
    assert result.status_code == 200
    assert result.json()["facts"]["rows"][0]["channel"] != "线上"
