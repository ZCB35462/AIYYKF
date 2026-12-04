from test_refactor_b_ask_resume import app_client, login


def test_workspace_context_uses_authorized_dm_coverage(tmp_path):
    client, store = app_client(tmp_path)
    login(client)
    response = client.get("/api/analysis/context")
    assert response.status_code == 200
    body = response.json()
    import sqlite3
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        lo, hi = conn.execute("SELECT MIN(substr(occurred_at,1,10)),MAX(substr(occurred_at,1,10)) FROM cash_events WHERE region_code='CN-EAST'").fetchone()
    assert body["coverage"] == {"start": lo, "end": hi}
    assert body["is_demo"]
    assert "SQL" not in response.text


def test_controlled_filter_query_is_stored_in_same_conversation(tmp_path):
    client, store = app_client(tmp_path)
    csrf = login(client)
    headers = {"X-CSRF-Token": csrf}
    query = {"metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}, "group_by": ["channel"]}
    first = client.post("/api/analysis/query", json=query, headers=headers)
    assert first.status_code == 200
    body = first.json()
    assert body["history_saved"]
    assert body["state"] == "completed"
    thread = body["thread_id"]
    second = client.post("/api/analysis/query", json={**query, "thread_id": thread,
        "filters": [{"field": "channel", "op": "eq", "value": "线上"}]}, headers=headers)
    assert second.status_code == 200
    assert second.json()["thread_id"] == thread
    assert second.json()["query_spec"]["filters"][0]["value"] == "线上"
    assert len(client.get(f"/api/threads/{thread}/messages").json()["messages"]) == 4


def test_query_cannot_append_to_another_users_thread(tmp_path):
    client, store = app_client(tmp_path)
    csrf = login(client)
    query = {"metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}}
    first = client.post("/api/analysis/query", json=query, headers={"X-CSRF-Token": csrf}).json()
    west = login(client, "ops_west")
    response = client.post("/api/analysis/query", json={**query, "thread_id": first["thread_id"]}, headers={"X-CSRF-Token": west})
    assert response.status_code == 404


def test_ask_exposes_actual_anchor_facts_for_persistent_result(tmp_path, monkeypatch):
    import json
    from aiyykf.agents.model_gateway import ModelReply
    client, store = app_client(tmp_path)
    csrf = login(client)
    replies = [ModelReply(content=None, model="scripted", tool_calls=[{"id": "query", "type": "function", "function": {
        "name": "query_metrics", "arguments": json.dumps({"metric_ids": ["M03"], "period": {"start": "2026-02-01", "end": "2026-03-01"}, "group_by": ["channel"]})}}]),
        ModelReply(content="查询结果如下", model="scripted")]
    monkeypatch.setattr("aiyykf.agents.model_gateway.ModelGateway.respond", lambda *a, **k: replies.pop(0))
    response = client.post("/api/analysis/ask", json={"question": "2月各渠道净收款是多少？"}, headers={"X-CSRF-Token": csrf})
    body = response.json()
    assert body["facts"]["totals"]["M03"] > 0
    assert len(body["facts"]["rows"]) == 2
    assert body["facts"]["result_id"] == body["answer_result_id"]
    assert "SELECT " not in response.text


def test_favorite_saves_definition_and_export_rechecks_ownership(tmp_path):
    client, store = app_client(tmp_path)
    csrf = login(client)
    headers = {"X-CSRF-Token": csrf}
    query = {"metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}, "group_by": ["channel"]}
    body = client.post("/api/analysis/query", json=query, headers=headers).json()
    result_id = body["answer_result_id"]
    saved = client.post("/api/analysis/favorites", json={"result_id": result_id}, headers=headers)
    assert saved.status_code == 200
    items = client.get("/api/analysis/favorites").json()["favorites"]
    assert len(items) == 1 and items[0]["query_spec"]["metric_ids"] == ["M01"]
    assert "totals" not in str(items)
    assert client.post("/api/analysis/export", json={"result_id": result_id}, headers=headers).status_code == 403
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET capabilities=capabilities||',export_analysis' WHERE user_id='ops_east'")
    conn.commit()
    exported = client.post("/api/analysis/export", json={"result_id": result_id}, headers=headers)
    assert exported.status_code == 200 and "text/csv" in exported.headers["content-type"]
    assert "支付成功金额（元）" in exported.text
    import sqlite3
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        conn.execute("UPDATE cash_events SET amount_cent=amount_cent+1 WHERE event_type='payment'")
    assert len(client.get("/api/analysis/favorites").json()["favorites"]) == 1
    assert client.post("/api/analysis/export", json={"result_id": result_id}, headers=headers).status_code == 409
    west = login(client, "ops_west")
    assert client.get("/api/analysis/favorites").json()["favorites"] == []


def test_business_risk_deduction_is_off_by_default(tmp_path, monkeypatch):
    from aiyykf.core import prompt_assets
    original = prompt_assets.render_template
    values = []
    def capture(template_id, variables, **kwargs):
        if template_id == "chatbi.intent_planning":
            values.append(variables["deduction_enabled"])
        return original(template_id, variables, **kwargs)
    monkeypatch.setattr(prompt_assets, "render_template", capture)
    monkeypatch.setattr("aiyykf.analysis.graph.run_analysis", lambda *a, **k: {"status": "completed", "content": "未执行经营操作"})
    client, _ = app_client(tmp_path)
    csrf = login(client)
    client.post("/api/analysis/ask", json={"question": "支付金额？"}, headers={"X-CSRF-Token": csrf})
    assert values == [False]


def test_export_total_units_and_formula_text_are_safe(tmp_path):
    import json
    client, store = app_client(tmp_path)
    csrf = login(client)
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET capabilities=capabilities||',export_analysis' WHERE user_id='ops_east'")
    conn.commit()
    body = client.post("/api/analysis/query", json={"metric_ids": ["M01"],
        "period": {"start": "2026-02-01", "end": "2026-03-01"}}, headers={"X-CSRF-Token": csrf}).json()
    result_id = body["answer_result_id"]
    exported = client.post("/api/analysis/export", json={"result_id": result_id}, headers={"X-CSRF-Token": csrf})
    assert "支付成功金额（元）" in exported.text
    snapshot = json.loads(conn.execute("SELECT snapshot_json FROM query_results WHERE result_id=?", (result_id,)).fetchone()[0])
    snapshot["facts"]["rows"] = [{"channel": "=2+2", "M01": 12345}]
    conn.execute("UPDATE query_results SET snapshot_json=? WHERE result_id=?", (json.dumps(snapshot), result_id))
    conn.commit()
    escaped = client.post("/api/analysis/export", json={"result_id": result_id}, headers={"X-CSRF-Token": csrf})
    assert "'=2+2" in escaped.text and "123.45" in escaped.text


def test_context_fails_closed_when_cash_view_drifted(tmp_path):
    import sqlite3
    client, _ = app_client(tmp_path)
    login(client)
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        conn.execute("DROP VIEW dm_cash")
        conn.execute("CREATE VIEW dm_cash AS SELECT * FROM cash_events")
    response = client.get("/api/analysis/context")
    assert response.status_code == 503
    assert "dm_cash" not in response.text


def test_favorites_do_not_survive_unauthorized_scope_change(tmp_path):
    client, store = app_client(tmp_path)
    csrf = login(client)
    headers = {"X-CSRF-Token": csrf}
    body = client.post("/api/analysis/query", json={"metric_ids": ["M01"],
        "period": {"start": "2026-02-01", "end": "2026-03-01"}}, headers=headers).json()
    client.post("/api/analysis/favorites", json={"result_id": body["answer_result_id"]}, headers=headers)
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-WEST' WHERE user_id='ops_east'")
    conn.commit()
    assert client.get("/api/analysis/favorites").json()["favorites"] == []
