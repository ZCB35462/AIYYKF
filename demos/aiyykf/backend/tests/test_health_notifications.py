"""External health notifications use a persisted outbox and never expose secrets."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from test_semantic_catalog_admin import _app


def _drift(store, connection_id="local-demo"):
    store._sync_source_health_issue(
        "semantic-cash-v1",
        connection_id,
        {"ok": False, "message": "来源结构已变化", "changed": ["dm_cash"]},
    )


def test_webhook_outbox_delivers_opened_event(tmp_path, monkeypatch):
    client, csrf = _app(tmp_path)
    store = client.app.state.semantic_catalog_store
    policy = client.patch(
        "/api/admin/workspace/semantic-catalog/health-policy",
        headers={"X-CSRF-Token": csrf},
        json={"overdue_hours": 1, "escalation_hours": 2, "notification_channel": "webhook"},
    )
    assert policy.status_code == 200, policy.text
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            received.append(json.loads(self.rfile.read(length) or b"{}"))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_args):
            return None

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv(
        "AIYYKF_HEALTH_WEBHOOK_URL",
        f"http://127.0.0.1:{server.server_address[1]}/health",
    )
    try:
        _drift(store)
        result = store.dispatch_health_notifications()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert result["sent"] == 1, result
    assert received[0]["event"] == "opened"
    assert received[0]["issue_id"].startswith("issue-")
    assert received[0]["details"]["changed"] == ["dm_cash"]
    overview = store.health_overview()
    assert overview["policy"]["webhook_configured"] is True
    assert overview["notifications"]["sent"] == 1
    assert overview["notifications"]["recent"][0]["event"] == "opened"


def test_webhook_outbox_skips_when_url_is_not_configured(tmp_path, monkeypatch):
    client, csrf = _app(tmp_path)
    store = client.app.state.semantic_catalog_store
    policy = client.patch(
        "/api/admin/workspace/semantic-catalog/health-policy",
        headers={"X-CSRF-Token": csrf},
        json={"overdue_hours": 1, "escalation_hours": 2, "notification_channel": "webhook"},
    )
    assert policy.status_code == 200, policy.text
    monkeypatch.delenv("AIYYKF_HEALTH_WEBHOOK_URL", raising=False)
    _drift(store)
    result = store.dispatch_health_notifications()
    assert result["skipped"] == 1, result
    overview = store.health_overview()
    assert overview["notifications"]["skipped"] == 1
    assert overview["notifications"]["recent"][0]["last_error"] == "WEBHOOK_NOT_CONFIGURED"


@pytest.mark.parametrize("notification_format", ["wecom", "dingtalk"])
def test_vendor_text_payload_formats(tmp_path, monkeypatch, notification_format):
    client, csrf = _app(tmp_path)
    store = client.app.state.semantic_catalog_store
    policy = client.patch(
        "/api/admin/workspace/semantic-catalog/health-policy",
        headers={"X-CSRF-Token": csrf},
        json={
            "overdue_hours": 1,
            "escalation_hours": 2,
            "notification_channel": "webhook",
            "notification_format": notification_format,
        },
    )
    assert policy.status_code == 200, policy.text
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            received.append(json.loads(self.rfile.read(length) or b"{}"))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_args):
            return None

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv(
        "AIYYKF_HEALTH_WEBHOOK_URL",
        f"http://127.0.0.1:{server.server_address[1]}/health",
    )
    try:
        _drift(store)
        result = store.dispatch_health_notifications()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert result["sent"] == 1, result
    assert received[0]["msgtype"] == "text"
    assert "opened" in received[0]["text"]["content"]


def test_email_outbox_delivers_message(tmp_path, monkeypatch):
    client, csrf = _app(tmp_path)
    store = client.app.state.semantic_catalog_store
    policy = client.patch(
        "/api/admin/workspace/semantic-catalog/health-policy",
        headers={"X-CSRF-Token": csrf},
        json={
            "overdue_hours": 1,
            "escalation_hours": 2,
            "notification_channel": "email",
        },
    )
    assert policy.status_code == 200, policy.text
    sent_messages: list[object] = []

    class FakeSMTP:
        def __init__(self, *_args, **_kwargs):
            self.started_tls = False

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def starttls(self):
            self.started_tls = True

        def login(self, *_args):
            return None

        def send_message(self, message):
            sent_messages.append(message)

    monkeypatch.setenv("AIYYKF_HEALTH_EMAIL_TO", "ops@example.com")
    monkeypatch.setenv("AIYYKF_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("AIYYKF_SMTP_SECURITY", "none")
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    _drift(store)
    result = store.dispatch_health_notifications()
    assert result["sent"] == 1, result
    assert sent_messages[0]["To"] == "ops@example.com"
    assert "opened" in sent_messages[0]["Subject"]
    assert "dm_cash" in sent_messages[0].get_content()


def test_email_outbox_skips_without_smtp_configuration(tmp_path, monkeypatch):
    client, csrf = _app(tmp_path)
    store = client.app.state.semantic_catalog_store
    policy = client.patch(
        "/api/admin/workspace/semantic-catalog/health-policy",
        headers={"X-CSRF-Token": csrf},
        json={
            "overdue_hours": 1,
            "escalation_hours": 2,
            "notification_channel": "email",
        },
    )
    assert policy.status_code == 200, policy.text
    for key in (
        "AIYYKF_HEALTH_EMAIL_TO",
        "AIYYKF_SMTP_HOST",
        "AIYYKF_SMTP_USER",
        "AIYYKF_SMTP_PASSWORD",
    ):
        monkeypatch.delenv(key, raising=False)
    _drift(store)
    result = store.dispatch_health_notifications()
    assert result["skipped"] == 1, result
    assert store.health_overview()["notifications"]["recent"][0]["last_error"] == "EMAIL_NOT_CONFIGURED"
