"""Connector-level contracts that do not require a live database."""

from __future__ import annotations

from aiyykf.data.connectors import PostgresConnector, _ExternalConnection


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    def execute(self, sql: str, params=None):
        self.calls.append((sql, params))
        return self


def test_external_execute_translates_params_and_escapes_literal_percent() -> None:
    recorder = _Recorder()
    conn = _ExternalConnection(recorder, "analytics")

    conn.execute(
        "SELECT :alpha, amount::date FROM t "
        "WHERE source_ref NOT LIKE 'test-%'",
        {"alpha": 1},
    )

    sql, params = recorder.calls[0]
    assert sql == (
        "SELECT %(alpha)s, amount::date FROM t "
        "WHERE source_ref NOT LIKE 'test-%%'"
    )
    assert params == {"alpha": 1}


def test_postgres_connector_passes_configured_sslmode(monkeypatch) -> None:
    import psycopg

    captured: dict = {}

    class FakeConnection:
        read_only = False

    def fake_connect(dsn, **kwargs):
        captured["dsn"] = dsn
        captured.update(kwargs)
        return FakeConnection()

    monkeypatch.setenv("AIYYKF_TEST_SSL_DSN", "postgresql://demo.invalid/db")
    monkeypatch.setattr(psycopg, "connect", fake_connect)
    PostgresConnector(
        secret_ref="AIYYKF_TEST_SSL_DSN",
        schema_name="analytics",
        sslmode="verify-full",
    )._connect()
    assert captured["sslmode"] == "verify-full"
