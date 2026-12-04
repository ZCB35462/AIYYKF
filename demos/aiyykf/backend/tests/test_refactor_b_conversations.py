import json
import sqlite3

import pytest

from aiyykf.core.history_access import ThreadAccess
from aiyykf.core.identity import AccessDenied, AccountStore, Identity


def owner(user="ops_east", revision=1):
    return Identity(user_id=user, capabilities=frozenset({"run_analysis"}),
                    data_scopes=frozenset({"CN-EAST"}), grant_revision=revision)


def access():
    return ThreadAccess(grant_revision=1, data_scopes=["CN-EAST"], dependencies_complete=True)


@pytest.fixture
def database(tmp_path):
    db = tmp_path / "app.sqlite"
    accounts = AccountStore(db_path=db)
    accounts.seed_demo_accounts()
    accounts.close()
    return db


def save(store, turn="turn1", thread_id=None):
    return store.append_turn(identity=owner(), workspace="analysis", question="支付金额？",
        answer="100元", response={"facts": {"totals": {"M01": 10000}}, "sql": "SECRET SQL"},
        access=access(), turn_id=turn, thread_id=thread_id, result_id="result-"+turn)


def test_two_turns_persist_across_restart(database):
    from aiyykf.core.conversations import ConversationStore
    first = ConversationStore(database)
    thread = save(first)
    save(first, "turn2", thread)
    restored = ConversationStore(database).read(thread, owner())
    assert len(restored["messages"]) == 4
    assert restored["messages"][-1]["result_id"] == "result-turn2"
    assert restored["messages"][-1]["result"]["history_saved"] is True
    assert restored["messages"][-1]["result"]["thread_id"] == thread
    assert "SECRET SQL" not in json.dumps(restored)


def test_owner_workspace_and_revision_checked(database):
    from aiyykf.core.conversations import ConversationStore
    store = ConversationStore(database)
    thread = save(store)
    with pytest.raises(KeyError):
        store.read(thread, owner("ops_west"))
    with pytest.raises(AccessDenied):
        store.read(thread, owner(revision=2))
    with pytest.raises(AccessDenied):
        store.read(thread, owner(), workspace="knowledge")


def test_same_turn_is_idempotent(database):
    from aiyykf.core.conversations import ConversationStore
    store = ConversationStore(database)
    thread = save(store)
    save(store, thread_id=thread)
    assert len(store.read(thread, owner())["messages"]) == 2


def test_legacy_migration_preserves_missing_evidence(database):
    accounts = AccountStore(db_path=database)
    accounts.record_thread(thread_id="old", user_id="ops_east", workspace="analysis",
        title="old", question="old question", answer="old answer", state="completed")
    accounts.close()
    from aiyykf.core.conversations import ConversationStore
    first = ConversationStore(database)
    second = ConversationStore(database)
    messages = second.read("old", owner())["messages"]
    assert len(messages) == 2
    assert all(m["result_id"] is None for m in messages)
    assert messages[-1]["content"] == "old answer"
    assert messages[-1]["legacy"]


def test_legacy_without_dependencies_stays_unreadable(database):
    with sqlite3.connect(database) as conn:
        conn.execute("INSERT INTO threads(thread_id,user_id,workspace,title,question,answer) VALUES ('unknown','ops_east','analysis','sensitive','secret','secret')")
    from aiyykf.core.conversations import ConversationStore
    with pytest.raises(AccessDenied):
        ConversationStore(database).read("unknown", owner())


def test_failed_second_message_rolls_back_whole_turn(database):
    from aiyykf.core.conversations import ConversationStore
    store = ConversationStore(database)
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TRIGGER reject_assistant BEFORE INSERT ON messages WHEN NEW.role='assistant' BEGIN SELECT RAISE(ABORT,'simulated'); END")
    with pytest.raises(sqlite3.IntegrityError):
        save(store)
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM query_results").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM threads").fetchone()[0] == 0


def test_knowledge_without_current_scope_cannot_read_even_uncited_history(database):
    from aiyykf.core.conversations import ConversationStore
    store = ConversationStore(database)
    who = Identity(user_id="ops_east", doc_scopes=frozenset({"employee"}))
    thread = store.append_turn(identity=who, workspace="knowledge", question="question", answer="no evidence",
        response={"mode": "no_answer"}, access=ThreadAccess(grant_revision=1, dependencies_complete=True), turn_id="kn")
    with pytest.raises(AccessDenied):
        store.read(thread, Identity(user_id="ops_east"))

