"""Independent row oracles for published row-level authorization."""

import json
import sqlite3

from test_semantic_catalog_admin import _app, view


def configured_client(tmp_path, rules):
    client, csrf = _app(tmp_path)
    state = view(client)
    # All five records are in the query period. Only east/online and west/offline
    # belong to the two grants; east/offline and west/online are counterexamples.
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        conn.execute("DELETE FROM cash_events")
        conn.execute("INSERT OR IGNORE INTO dim_region VALUES ('CN-ALL','Global fixture')")
        conn.executemany(
            "INSERT INTO cash_events(event_id,event_type,amount_cent,occurred_at,"
            "source_ref,region_code,channel) VALUES (?,'payment',?,?,?,?,?)",
            [
                ("allowed-east", 100, "2026-02-01", "order-1", "CN-EAST", "online"),
                ("forbidden-east", 1000, "2026-02-02", "order-2", "CN-EAST", "offline"),
                ("forbidden-west", 10000, "2026-02-03", "order-3", "CN-WEST", "online"),
                ("allowed-west", 200, "2026-02-04", "order-4", "CN-WEST", "offline"),
                ("global-record", 999900, "2026-02-05", "order-5", "CN-ALL", "online"),
            ],
        )
        from aiyykf.data.dm_views import refresh_cash_aggregate
        refresh_cash_aggregate(conn)
    saved = client.patch(
        "/api/admin/workspace/semantic-catalog/scope-rules",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": state["revision"], "rules": rules},
    )
    assert saved.status_code == 200, saved.text
    published = client.post(
        "/api/admin/workspace/semantic-catalog/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_revision": view(client)["revision"]},
    )
    assert published.status_code == 200, published.text
    return client


def login_scoped(client, scopes):
    conn = client.app.state.account_store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes=? WHERE user_id='ops_east'", (scopes,))
    conn.commit()
    response = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def rules_for(token, region, channel):
    return [
        {"scope_value": token, "field_key": "region", "field_value": region},
        {"scope_value": token, "field_key": "channel", "field_value": channel},
    ]


SPEC = {"metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}}


def test_two_grants_do_not_authorize_cross_product_rows(tmp_path):
    client = configured_client(
        tmp_path,
        rules_for("CN-EAST", "CN-EAST", "online")
        + rules_for("CN-WEST", "CN-WEST", "offline"),
    )
    csrf = login_scoped(client, "CN-EAST,CN-WEST")
    response = client.post("/api/analysis/query", headers={"X-CSRF-Token": csrf}, json=SPEC)
    assert response.status_code == 200, response.text
    assert response.json()["totals"]["M01"] == 300

    context = client.get("/api/analysis/context")
    assert context.status_code == 200, context.text
    assert context.json()["coverage"] == {"start": "2026-02-01", "end": "2026-02-04"}
    reply = client.post("/mcp", headers={"X-CSRF-Token": csrf}, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "query_metrics", "arguments": SPEC},
    }).json()
    assert not reply["result"].get("isError"), reply
    result = json.loads(reply["result"]["content"][0]["text"])
    assert result["totals"]["M01"] == 300

    plan = client.post("/api/analysis/semantic-plan", headers={"X-CSRF-Token": csrf}, json={
        **SPEC, "dimensions": [], "filters": {},
    })
    assert plan.status_code == 200, plan.text
    assert plan.json()["totals"]["M01"] == 300

    conn = client.app.state.account_store._require_conn()
    conn.execute("UPDATE accounts SET capabilities=capabilities||',export_analysis' WHERE user_id='ops_east'")
    conn.commit()
    exported = client.post("/api/analysis/export", headers={"X-CSRF-Token": csrf}, json={
        "result_id": response.json()["result_id"],
    })
    assert exported.status_code == 200, exported.text
    assert "3.00" in exported.text
    assert "113.00" not in exported.text

    # Deliberately request every record ref to prove the drilldown rechecks rows.
    from aiyykf.analysis.catalog import ACTIVE_QUERY_CATALOG, ACTIVE_SCOPE_COLUMN, ACTIVE_SCOPE_RULES
    from aiyykf.analysis.compare import _fetch_records
    from aiyykf.core.contracts import RequestContext
    from aiyykf.core.settings import Budget

    snapshot = client.app.state.semantic_catalog_store.active_snapshot()[1]
    token = ACTIVE_QUERY_CATALOG.set(snapshot["catalog"])
    scope_token = ACTIVE_SCOPE_COLUMN.set(snapshot["scope_column"])
    rule_token = ACTIVE_SCOPE_RULES.set(tuple(snapshot["scope_rules"]))
    try:
        rows = _fetch_records(client.app.state.business_db_path, [
            "allowed-east", "allowed-west", "forbidden-east", "forbidden-west", "global-record",
        ], ctx=RequestContext(
            identity=client.app.state.account_store.identity_for_session(client.cookies["session"]),
            trace_id="scope-drilldown", budget=Budget(),
        ))
    finally:
        ACTIVE_QUERY_CATALOG.reset(token)
        ACTIVE_SCOPE_COLUMN.reset(scope_token)
        ACTIVE_SCOPE_RULES.reset(rule_token)
    assert {row["event_id"] for row in rows} == {"allowed-east", "allowed-west"}


def test_business_scope_token_is_resolved_before_region_capability_check(tmp_path):
    client = configured_client(tmp_path, rules_for("sales-team", "CN-EAST", "online"))
    csrf = login_scoped(client, "sales-team")
    response = client.post("/api/analysis/query", headers={"X-CSRF-Token": csrf}, json=SPEC)
    assert response.status_code == 200, response.text
    assert response.json()["totals"]["M01"] == 100


def test_empty_scope_and_custom_column_never_gain_global_records():
    from aiyykf.analysis.catalog import resolve_scope_conditions

    groups, denied = resolve_scope_conditions((), ())
    assert denied is True and groups == ()
    groups, denied = resolve_scope_conditions((), ("online",), default_column="channel")
    assert denied is False
    assert "CN-ALL" not in str(groups)


def test_repeated_values_allow_union_only_inside_the_same_grant():
    from aiyykf.analysis.catalog import resolve_scope_conditions, scope_predicate

    rules = [
        {"scope_value": "east", "column": "region_code", "field_value": "CN-EAST"},
        {"scope_value": "east", "column": "channel", "field_value": "online"},
        {"scope_value": "east", "column": "channel", "field_value": "offline"},
        {"scope_value": "west", "column": "region_code", "field_value": "CN-WEST"},
        {"scope_value": "west", "column": "channel", "field_value": "offline"},
    ]
    groups, denied = resolve_scope_conditions(rules, ("east", "west"))
    params = {}
    where = scope_predicate(groups, denied, params)
    with sqlite3.connect(":memory:") as conn:
        conn.execute("CREATE TABLE sample(region_code TEXT, channel TEXT, amount INTEGER)")
        conn.executemany("INSERT INTO sample VALUES (?,?,?)", [
            ("CN-EAST", "online", 100), ("CN-EAST", "offline", 200),
            ("CN-WEST", "offline", 300), ("CN-WEST", "online", 9000),
        ])
        assert conn.execute("SELECT SUM(amount) FROM sample WHERE " + where, params).fetchone()[0] == 600


def test_unmatched_scope_has_no_available_metric_and_no_result(tmp_path):
    client = configured_client(tmp_path, rules_for("sales-team", "CN-EAST", "online"))
    csrf = login_scoped(client, "not-granted")
    response = client.post("/api/analysis/query", headers={"X-CSRF-Token": csrf}, json=SPEC)
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "METRIC_UNAVAILABLE"
    assert client.get("/api/analysis/catalog").json()["metrics"] == []


def test_plan_compiler_preserves_two_grants_outside_http_context(tmp_path):
    from aiyykf.analysis.catalog import ACTIVE_SCOPE_COLUMN, ACTIVE_SCOPE_RULES
    from aiyykf.analysis.query_plan import build_plan, compile_plan
    from aiyykf.core.contracts import RequestContext
    from aiyykf.core.identity import Identity
    from aiyykf.core.settings import Budget

    client = configured_client(tmp_path,
        rules_for("CN-EAST", "CN-EAST", "online")
        + rules_for("CN-WEST", "CN-WEST", "offline"))
    service = client.app.state.release_service
    snapshot = client.app.state.semantic_catalog_store.active_snapshot()[1]
    identity = Identity(user_id="reader", capabilities={"run_analysis"}, data_scopes={"CN-EAST", "CN-WEST"})
    token = ACTIVE_SCOPE_COLUMN.set(snapshot["scope_column"])
    rules_token = ACTIVE_SCOPE_RULES.set(tuple(snapshot["scope_rules"]))
    try:
        plan = build_plan(service.active_model(), metric_ids=["M01"], period=SPEC["period"],
            ctx=RequestContext(identity=identity, trace_id="plan-test", budget=Budget()),
            release=service.active_release())
    finally:
        ACTIVE_SCOPE_COLUMN.reset(token)
        ACTIVE_SCOPE_RULES.reset(rules_token)
    compiled = compile_plan(plan)[0]
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        rows = conn.execute(compiled.sql, compiled.params).fetchall()
    assert rows[0][-1] == 300

    from aiyykf.analysis.query_plan import _version_fingerprint
    changed_groups = ((("region_code", ("CN-EAST",)), ("channel", ("offline",))),)
    assert _version_fingerprint(service.active_model(), ("M01",), plan.scope_groups, False) != _version_fingerprint(
        service.active_model(), ("M01",), changed_groups, False
    )


def test_published_scope_tokens_can_be_assigned_through_account_admin(tmp_path):
    client = configured_client(tmp_path, rules_for("sales-team", "CN-EAST", "online"))
    account_options = client.get("/api/admin/workspace/accounts")
    assert account_options.status_code == 200, account_options.text
    assert "sales-team" in account_options.json()["regions"]
    csrf = client.post("/api/auth/login", json={
        "username": "permission_admin", "password": "demo-admin",
    }).json()["csrf_token"]
    created = client.post("/api/admin/workspace/accounts", headers={"X-CSRF-Token": csrf}, json={
        "user_id": "mapped_sales", "role": "business", "data_scopes": ["sales-team"],
        "doc_scopes": [], "password": "sample-pass-1",
    })
    assert created.status_code == 200, created.text
    user = client.post("/api/auth/login", json={"username": "mapped_sales", "password": "sample-pass-1"})
    assert user.status_code == 200, user.text
    response = client.post("/api/analysis/query", headers={"X-CSRF-Token": user.json()["csrf_token"]}, json=SPEC)
    assert response.status_code == 200, response.text
    assert response.json()["totals"]["M01"] == 100


def test_publication_preview_flags_scope_only_changes(tmp_path):
    client = configured_client(tmp_path, rules_for("CN-EAST", "CN-EAST", "online"))
    csrf = client.post("/api/auth/login", json={
        "username": "permission_admin", "password": "demo-admin",
    }).json()["csrf_token"]
    saved = client.patch("/api/admin/workspace/semantic-catalog/scope-rules",
        headers={"X-CSRF-Token": csrf}, json={
            "expected_revision": view(client)["revision"],
            "rules": rules_for("CN-EAST", "CN-EAST", "offline"),
        })
    assert saved.status_code == 200, saved.text
    diff = client.get("/api/admin/workspace/semantic-catalog/release-impact").json()["diff"]
    assert diff["scope_changed"] is True
    assert diff["has_changes"] is True
    assert "M01" in diff["impacted_metrics"]
