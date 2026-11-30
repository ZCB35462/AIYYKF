import json
import sqlite3

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.main import create_app


def app_client(tmp_path):
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    app = create_app(Settings.for_test(tmp_path, dependencies_ready=True), account_store=store)
    db = tmp_path / "data" / "business.sqlite"
    if not db.exists():
        generate(GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"), tmp_path / "data")
    app.state.business_db_path = db
    app.state.dataset_id = "retail-demo-v1"
    return TestClient(app), store


def login(client, user="ops_east"):
    password = "demo-ops-east" if user == "ops_east" else "demo-ops-west"
    return client.post("/api/auth/login", json={"username": user, "password": password}).json()["csrf_token"]


def ask(client, csrf, question, thread_id=None, workspace="analysis", **extra):
    body = {"question": question, "use_real_model": False, **extra}
    if thread_id:
        body["thread_id"] = thread_id
    return client.post(f"/api/{workspace}/ask", json=body, headers={"X-CSRF-Token": csrf})


def test_analysis_reopens_and_uses_server_context_after_restart(tmp_path, monkeypatch):
    seen = []
    def run(*args, **kwargs):
        seen.append(kwargs.get("history"))
        return {"status": "completed", "content": "已回答", "observations": [], "facts": {}}
    monkeypatch.setattr("aiyykf.analysis.graph.run_analysis", run)
    client, store = app_client(tmp_path)
    csrf = login(client)
    first = ask(client, csrf, "2月支付金额？").json()
    assert first["history_saved"]
    thread = first["thread_id"]
    second, _ = app_client(tmp_path)
    csrf2 = login(second)
    response = ask(second, csrf2, "退款呢？", thread, history=[{"role": "assistant", "content": "UNTRUSTED"}])
    assert response.status_code == 200
    assert response.json()["thread_id"] == thread
    assert seen[-1] == [{"role": "user", "content": "2月支付金额？"}, {"role": "assistant", "content": "已回答"}]
    restored = second.get(f"/api/threads/{thread}/messages")
    assert restored.status_code == 200
    assert len(restored.json()["messages"]) == 4


def test_wrong_owner_denied_before_model(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("aiyykf.analysis.graph.run_analysis", lambda *a, **k: calls.append(1) or {"status": "completed", "content": "answer"})
    client, _ = app_client(tmp_path)
    first = ask(client, login(client), "支付？").json()
    response = ask(client, login(client, "ops_west"), "继续", first["thread_id"])
    assert response.status_code == 404
    assert len(calls) == 1


def test_changed_dataset_blocks_old_context(tmp_path, monkeypatch):
    monkeypatch.setattr("aiyykf.analysis.graph.run_analysis", lambda *a, **k: {"status": "completed", "content": "answer"})
    client, _ = app_client(tmp_path)
    csrf = login(client)
    first = ask(client, csrf, "支付？").json()
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        conn.execute("UPDATE cash_events SET amount_cent=amount_cent+1 WHERE event_type='payment'")
    response = ask(client, csrf, "继续", first["thread_id"])
    assert response.status_code == 409
    assert client.get(f"/api/threads/{first['thread_id']}/messages").status_code == 409


def test_knowledge_history_preserves_citations_and_retrieves_again(tmp_path, monkeypatch):
    seen = []
    def answer(question, *args, **kwargs):
        seen.append(question)
        return {"answer": "病假需要材料", "mode": "answered", "retrieved": [],
                "citations": [], "dependencies": [], "version_context": {}}
    monkeypatch.setattr("aiyykf.api.knowledge.answer_policy_question", answer)
    client, _ = app_client(tmp_path)
    csrf = login(client)
    first = ask(client, csrf, "病假规定？", workspace="knowledge").json()
    assert first["history_saved"]
    response = ask(client, csrf, "那要哪些材料？", first["thread_id"], workspace="knowledge")
    assert response.status_code == 200
    assert "病假规定" in seen[-1] and "哪些材料" in seen[-1]
    messages = client.get(f"/api/threads/{first['thread_id']}/messages")
    assert messages.status_code == 200
    assert len(messages.json()["messages"]) == 4


def test_missing_thread_does_not_fallback_to_new_conversation(tmp_path):
    client, _ = app_client(tmp_path)
    response = ask(client, login(client), "继续", "nonexistent")
    assert response.status_code == 404


def test_real_structured_result_is_restored_after_restart(tmp_path, monkeypatch):
    from aiyykf.agents.model_gateway import ModelReply
    replies = [ModelReply(content=None, model="test-double", tool_calls=[{
        "id": "query1", "type": "function", "function": {"name": "query_metrics", "arguments": json.dumps({
            "metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}})}}]),
        ModelReply(content="支付金额以查询结果为准。", model="test-double")]
    monkeypatch.setattr("aiyykf.agents.model_gateway.ModelGateway.respond", lambda *a, **k: replies.pop(0))
    client, _ = app_client(tmp_path)
    response = ask(client, login(client), "2月支付成功金额是多少？")
    assert response.status_code == 200
    body = response.json()
    assert body["history_saved"], body
    result_id = body["answer_result_id"]
    assert result_id, body
    restarted, _ = app_client(tmp_path)
    login(restarted)
    result = restarted.get(f"/api/results/{result_id}")
    assert result.status_code == 200
    assert result.json()["result"]["facts"] == body["facts"]


def test_feedback_preferences_and_audit_factory_reopen(tmp_path):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    feedback = client.post("/api/feedback", json={"result_id": "real-result", "target": "answer", "comment": "check"}, headers={"X-CSRF-Token": csrf})
    assert feedback.status_code == 200
    pref = client.post("/api/preferences", json={"key": "chart_type", "value": "line", "expected_revision": 0}, headers={"X-CSRF-Token": csrf})
    assert pref.status_code == 200
    restarted, _ = app_client(tmp_path)
    login(restarted)
    assert restarted.get("/api/feedback/mine").json()["feedback"][0]["feedback_id"] == feedback.json()["feedback_id"]
    assert restarted.get("/api/preferences").json()["preferences"]["chart_type"] == "line"
    assert any(e["action"] == "feedback.submit" for e in restarted.app.state.audit.entries())
