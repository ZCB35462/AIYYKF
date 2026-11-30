import json

import pytest

from aiyykf.core.identity import AccountStore, Identity


@pytest.fixture
def database(tmp_path):
    db = tmp_path / "app.sqlite"
    store = AccountStore(db_path=db)
    store.seed_demo_accounts()
    store.close()
    return db


def user():
    return Identity(user_id="ops_east", capabilities=frozenset({"submit_feedback", "review_feedback"}), data_scopes=frozenset({"CN-EAST"}))


def test_feedback_and_review_survive_restart(database):
    from aiyykf.improvement.feedback import FeedbackService, RootCause
    first = FeedbackService(db_path=database)
    view = first.submit_feedback(user(), "result1", "answer", "incorrect")
    second = FeedbackService(db_path=database)
    second.review_feedback(user(), view.feedback_id, RootCause.DATA, ["evidence1"])
    assert FeedbackService(db_path=database).get_feedback(user(), view.feedback_id).root_cause == RootCause.DATA
    assert first.get_feedback(user(), view.feedback_id).revision == 2


def test_preferences_revision_is_shared_between_instances(database):
    from aiyykf.improvement.preferences import PreferenceService
    first, second = PreferenceService(db_path=database), PreferenceService(db_path=database)
    first.set_preference(user(), "chart_type", "bar", expected_revision=0)
    assert second.list_mine(user()) == {"chart_type": "bar"}
    with pytest.raises(ValueError):
        second.set_preference(user(), "chart_type", "line", expected_revision=0)
    second.set_preference(user(), "chart_type", "line", expected_revision=1)
    assert first.current_revision(user()) == 2
    assert first.list_mine(user())["chart_type"] == "line"


def test_scope_preference_cannot_expand_current_grant(database):
    from aiyykf.improvement.preferences import PreferenceService
    from aiyykf.core.identity import AccessDenied
    with pytest.raises(AccessDenied):
        PreferenceService(db_path=database).set_preference(user(), "default_filter_scope", "CN-ALL", expected_revision=0)


def test_audit_restart_and_recursive_secret_scrubbing(database):
    from aiyykf.core.audit import AuditLog
    log = AuditLog(db_path=database)
    log.record(action="check", user_id="ops_east", trace_id="t", outcome="ok",
        safe_details={"nested": {"api_key": "SECRET", "sql": "SELECT SECRET", "ok": "safe"}, "items": [{"password": "SECRET"}]})
    entries = AuditLog(db_path=database).entries()
    assert len(entries) == 1
    assert "SECRET" not in json.dumps(entries)
    assert entries[0]["safe_details"]["nested"]["ok"] == "safe"


def test_audit_nested_lists_cannot_hide_secrets(database):
    from aiyykf.core.audit import AuditLog
    log = AuditLog(db_path=database)
    log.record(action="nested", user_id="u", trace_id="t", outcome="ok",
               safe_details={"nested": [[{"api_key": "SECRET"}]]})
    assert "SECRET" not in json.dumps(log.entries())


def test_feedback_rejects_stale_write(database):
    from aiyykf.improvement.feedback import FeedbackService, RootCause
    first = FeedbackService(db_path=database)
    view = first.submit_feedback(user(), "result1", "answer", "incorrect")
    stale = view.model_copy(update={"revision": 2, "comment": "stale"})
    FeedbackService(db_path=database).review_feedback(user(), view.feedback_id, RootCause.DATA, [])
    with pytest.raises(ValueError):
        first._save(stale)
    assert first.get_feedback(user(), view.feedback_id).comment == "incorrect"


def test_state_initialization_before_accounts_is_recoverable(tmp_path):
    from aiyykf.core.audit import AuditLog
    from aiyykf.improvement.preferences import PreferenceService
    db = tmp_path / "first-audit.sqlite"
    AuditLog(db_path=db)
    accounts = AccountStore(db_path=db)
    accounts.seed_demo_accounts()
    prefs = PreferenceService(db_path=db)
    prefs.set_preference(user(), "chart_type", "bar", expected_revision=0)
    assert prefs.list_mine(user()) == {"chart_type": "bar"}


def test_concurrent_preference_writes_have_one_winner(database):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from aiyykf.improvement.preferences import PreferenceService
    barrier = Barrier(2)
    def write(value):
        service = PreferenceService(db_path=database)
        barrier.wait()
        try:
            service.set_preference(user(), "chart_type", value, expected_revision=0)
            return "saved"
        except ValueError:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ["bar", "line"]))
    assert sorted(results) == ["conflict", "saved"]
    assert PreferenceService(db_path=database).current_revision(user()) == 1
