"""Connector-level contracts that do not require a live database."""

from __future__ import annotations

from aiyykf.data.connectors import (
    DorisConnector,
    MySQLConnector,
    PostgresConnector,
    _ExternalConnection,
    _parse_mysql_dsn,
)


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


def test_mysql_dsn_parses_escaped_credentials() -> None:
    cfg = _parse_mysql_dsn("mysql://demo:p%40ss@db.example:3307/retail?charset=utf8mb4")
    assert cfg == {
        "host": "db.example",
        "port": 3307,
        "user": "demo",
        "password": "p@ss",
        "database": "retail",
        "charset": "utf8mb4",
    }


def test_mysql_discovery_returns_native_comments(monkeypatch) -> None:
    import pymysql

    rows = [
        (
            "cash_events",
            "table",
            "event_id",
            1,
            "varchar(64)",
            "NO",
            "现金事件宽表",
            "事件唯一标识",
        ),
        (
            "cash_events",
            "table",
            "amount_cent",
            2,
            "bigint",
            "NO",
            "现金事件宽表",
            "金额，单位分",
        ),
    ]
    captured: dict = {}

    class FakeCursor:
        def __init__(self):
            self._rows = []

        def execute(self, sql, params=None):
            captured.setdefault("queries", []).append((sql, params))
            if "information_schema.views" in sql:
                self._rows = []
            elif "information_schema" in sql:
                self._rows = rows
            else:
                self._rows = [(1,)]
            return self

        def fetchone(self):
            return self._rows[0] if self._rows else None

        def fetchall(self):
            return self._rows

        def __iter__(self):
            return iter(self._rows)

    class FakeConnection:
        def cursor(self):
            return FakeCursor()

        def close(self):
            captured["closed"] = True

    monkeypatch.setenv(
        "AIYYKF_TEST_MYSQL_DSN",
        "mysql://demo:secret@db.example:3306/retail",
    )
    def fake_connect(**kwargs):
        captured["kwargs"] = kwargs
        return FakeConnection()

    monkeypatch.setattr(pymysql, "connect", fake_connect)
    discovered = MySQLConnector(
        secret_ref="AIYYKF_TEST_MYSQL_DSN", schema_name="retail"
    ).discover()

    assert discovered[0]["physical_comment"] == "现金事件宽表"
    assert discovered[0]["columns"][0]["physical_comment"] == "事件唯一标识"
    assert discovered[0]["columns"][1]["physical_comment"] == "金额，单位分"
    assert captured["kwargs"]["host"] == "db.example"
    assert captured["closed"] is True


def test_doris_connector_uses_mysql_protocol_with_doris_dialect() -> None:
    connector = DorisConnector(secret_ref="AIYYKF_TEST_DORIS_DSN", schema_name="retail")
    assert connector.connector == "doris"
    assert connector.dialect == "doris"
