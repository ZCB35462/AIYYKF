"""The health scheduler belongs to the app lifespan, never the app factory."""

import threading

from fastapi.testclient import TestClient

from test_semantic_catalog_admin import _app, view


def test_scheduler_starts_on_startup_and_stops_before_app_closes(tmp_path, monkeypatch):
    monkeypatch.setenv("AIYYKF_HEALTH_INTERVAL_SECONDS", "1")
    monkeypatch.setattr("aiyykf.knowledge.pipeline.startup_index_self_heal", lambda *args: None)
    client, _csrf = _app(tmp_path)
    view(client)
    app = client.app
    checked = threading.Event()
    store = app.state.semantic_catalog_store
    original = store.check_source

    def observed_check(**kwargs):
        result = original(**kwargs)
        checked.set()
        return result

    monkeypatch.setattr(store, "check_source", observed_check)
    before = getattr(app.state, "health_thread", None)
    assert before is None or not before.is_alive(), "factory started a background worker"
    assert not any(thread.name == "aiyykf-source-health" for thread in threading.enumerate())
    with TestClient(app):
        assert checked.wait(5), "scheduled source inspection never ran"
        assert app.state.health_thread.is_alive()
    assert app.state.health_stop_event.is_set()
    assert not app.state.health_thread.is_alive(), "worker outlived the application"


def test_disabled_scheduler_never_creates_a_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("AIYYKF_HEALTH_INTERVAL_SECONDS", "0")
    monkeypatch.setattr("aiyykf.knowledge.pipeline.startup_index_self_heal", lambda *args: None)
    client, _csrf = _app(tmp_path)
    with TestClient(client.app):
        assert getattr(client.app.state, "health_thread", None) is None
