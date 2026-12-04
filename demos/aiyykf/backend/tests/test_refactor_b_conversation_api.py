import json

import pytest

from test_refactor_b_ask_resume import app_client, login, ask
from aiyykf.core.history_access import ThreadAccess


def save_knowledge(client, store):
    from aiyykf.core.conversation_access import readable_documents
    identity = store._load_identity("ops_east")
    docs = readable_documents(client.app, identity)
    key, digest = next(iter(docs.items()))
    thread = client.app.state.conversation_store.append_turn(identity=identity, workspace="knowledge",
        question="private question", answer="private answer", response={"answer": "private answer"},
        access=ThreadAccess(grant_revision=1, document_keys=[key], dependencies_complete=True),
        turn_id="knowledge-turn", result_id="knowledge-result",
        dependencies={"documents": [{"version_id": key, "content_hash": digest}]})
    return thread, key


def test_result_belongs_to_current_user_and_rechecks_documents(tmp_path, monkeypatch):
    client, store = app_client(tmp_path)
    csrf = login(client)
    thread, key = save_knowledge(client, store)
    assert client.get("/api/results/knowledge-result").status_code == 200
    monkeypatch.setattr("aiyykf.core.conversation_access.readable_documents", lambda *a: {})
    response = client.get("/api/results/knowledge-result")
    assert response.status_code == 409
    assert "private answer" not in response.text
    listing = client.get("/api/threads").json()["threads"]
    assert listing[0]["needs_reauth"]
    assert "private question" not in json.dumps(listing)
    login(client, "ops_west")
    assert client.get("/api/results/knowledge-result").status_code == 404
    assert client.get(f"/api/threads/{thread}/messages").status_code == 404


def test_changed_document_hash_blocks_continuation_before_retrieval(tmp_path, monkeypatch):
    client, store = app_client(tmp_path)
    csrf = login(client)
    thread, key = save_knowledge(client, store)
    monkeypatch.setattr("aiyykf.core.conversation_access.readable_documents", lambda *a: {key: "new-content"})
    def forbidden(*args, **kwargs):
        pytest.fail("retrieval must not run for stale history")
    monkeypatch.setattr("aiyykf.api.knowledge.answer_policy_question", forbidden)
    assert ask(client, csrf, "继续", thread, workspace="knowledge").status_code == 409


def test_history_write_failure_does_not_claim_saved(tmp_path, monkeypatch):
    client, store = app_client(tmp_path)
    csrf = login(client)
    monkeypatch.setattr("aiyykf.analysis.graph.run_analysis", lambda *a, **k: {"status": "completed", "content": "current answer"})
    def broken(**kwargs):
        raise RuntimeError("simulated disk error")
    monkeypatch.setattr(client.app.state.conversation_store, "append_turn", broken)
    response = ask(client, csrf, "支付？")
    assert response.status_code == 200
    assert response.json()["answer"] == "current answer"
    assert not response.json()["history_saved"]
    assert response.json()["thread_id"] is None


def test_migration_backup_is_complete_and_not_replaced(tmp_path):
    import sqlite3
    from aiyykf.core.identity import AccountStore
    from aiyykf.core.conversations import ConversationStore
    path = tmp_path / "legacy.sqlite"
    store = AccountStore(db_path=path)
    store.seed_demo_accounts()
    store.record_thread(thread_id="old", user_id="ops_east", workspace="analysis", title="old",
                        question="original", answer="original", state="completed")
    ConversationStore(path)
    backup = path.with_name(path.name + ".pre-b.sqlite")
    before = backup.read_bytes()
    ConversationStore(path)
    assert backup.read_bytes() == before
    with sqlite3.connect(backup) as conn:
        assert conn.execute("SELECT question FROM threads").fetchone()[0] == "original"
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='messages'").fetchone()


def test_missing_corpus_is_safe_reauth_error(tmp_path, monkeypatch):
    client, store = app_client(tmp_path)
    csrf = login(client)
    thread, key = save_knowledge(client, store)
    def unavailable(*args):
        raise ValueError("internal path must not leak")
    monkeypatch.setattr("aiyykf.core.conversation_access.readable_documents", unavailable)
    response = client.get(f"/api/threads/{thread}/messages")
    assert response.status_code == 409
    assert "internal path" not in response.text


def test_catalog_change_invalidates_saved_context(tmp_path, monkeypatch):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    monkeypatch.setattr("aiyykf.analysis.graph.run_analysis", lambda *a, **k: {"status": "completed", "content": "answer"})
    first = ask(client, csrf, "支付？").json()
    monkeypatch.setattr("aiyykf.core.conversation_access.catalog_fingerprint", lambda: "changed")
    assert client.get(f"/api/threads/{first['thread_id']}/messages").status_code == 409


def test_invalid_existing_migration_backup_blocks_upgrade(tmp_path):
    import sqlite3
    from aiyykf.core.identity import AccountStore
    from aiyykf.core.conversations import ConversationStore
    path = tmp_path / "legacy.sqlite"
    store = AccountStore(db_path=path)
    store.seed_demo_accounts()
    store.record_thread(thread_id="old", user_id="ops_east", workspace="analysis", title="old",
                        question="original", answer="original", state="completed")
    path.with_name(path.name + ".pre-b.sqlite").write_bytes(b"broken backup")
    with pytest.raises(RuntimeError, match="backup"):
        ConversationStore(path)
    with sqlite3.connect(path) as conn:
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='messages'").fetchone()
