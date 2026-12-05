"""MySQL and Doris connector safety contracts without a live server."""

from __future__ import annotations

import hashlib
import json

import pytest

from aiyykf.data.connectors import (
    ConnectorError,
    DorisConnector,
    MySQLConnector,
    _ExternalConnection,
    _MySQLConnection,
    _doris_privileges,
    _mysql_catalog,
    asset_fingerprint,
    asset_fingerprint_matches,
)


class _FakeCursor:
    def __init__(self, owner) -> None:
        self.owner = owner
        self.rows = []
        self.description = None
        self.closed = False

    def execute(self, sql, params=None):
        self.owner.queries.append((sql, params))
        self.rows, self.description = self.owner.handler(sql, params)
        return self

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)

    def __iter__(self):
        return iter(self.rows)

    def close(self):
        self.closed = True


class _FakeConnection:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.queries = []
        self.cursors = []
        self.closed = False

    def cursor(self):
        cursor = _FakeCursor(self)
        self.cursors.append(cursor)
        return cursor

    def close(self):
        self.closed = True


def _mysql_handler(*, columns=(), views=(), fail_on=None):
    def handler(sql, params):
        if fail_on and fail_on in sql:
            raise RuntimeError("driver detail secret=should-not-leak")
        if sql.startswith("SET ") or sql.startswith("START "):
            return [], None
        if "information_schema.views" in sql:
            return list(views), (("TABLE_NAME",), ("VIEW_DEFINITION",))
        if "information_schema.columns" in sql:
            return list(columns), (("COLUMN_NAME",),)
        if "SELECT VERSION()" in sql:
            return [("8.0.36",)], (("VERSION()",),)
        return [], None

    return handler


_DORIS_COLUMNS = (
    "UserIdentity",
    "Comment",
    "Password",
    "Roles",
    "GlobalPrivs",
    "CatalogPrivs",
    "DatabasePrivs",
    "TablePrivs",
    "ColPrivs",
    "ResourcePrivs",
    "WorkloadGroupPrivs",
)


def _doris_handler(
    *,
    global_privs=None,
    database_privs="internal.retail: Select_priv",
    workload_group_privs="normal: Usage_priv",
    description=None,
):
    row = (
        "'reader'@'%'",
        "",
        "No",
        "",
        global_privs,
        None,
        database_privs,
        None,
        None,
        None,
        workload_group_privs,
    )

    def handler(sql, params):
        if sql == "SHOW GRANTS":
            return [row], description or tuple((name,) for name in _DORIS_COLUMNS)
        if "SELECT VERSION()" in sql:
            return [("4.0.3",)], (("VERSION()",),)
        return [], None

    return handler


def _legacy_fingerprint(item: dict) -> str:
    legacy = {
        "name": item["name"],
        "type": item["type"],
        "columns": [
            {
                "name": column["name"],
                "ordinal": column["ordinal"],
                "data_type": column["data_type"],
                "nullable": column["nullable"],
            }
            for column in item["columns"]
        ],
    }
    if item.get("definition") is not None:
        legacy["definition"] = item["definition"]
    raw = json.dumps(legacy, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def test_asset_fingerprint_matches_legacy_and_ignores_comments() -> None:
    item = {
        "name": "dm_cash",
        "type": "view",
        "definition": "SELECT amount_cent FROM cash_events",
        "physical_comment": "旧注释",
        "columns": [
            {
                "name": "amount_cent",
                "ordinal": 1,
                "data_type": "bigint",
                "nullable": False,
                "physical_comment": "金额",
            }
        ],
    }
    expected = _legacy_fingerprint(item)
    assert asset_fingerprint(item) == expected
    changed_comments = {
        **item,
        "physical_comment": "新注释",
        "columns": [{**item["columns"][0], "physical_comment": "新金额"}],
    }
    assert asset_fingerprint(changed_comments) == expected

    table = {key: value for key, value in item.items() if key != "definition"}
    table["type"] = "table"
    assert asset_fingerprint(table) == _legacy_fingerprint(table)


def test_asset_fingerprint_matches_legacy_view_without_definition() -> None:
    item = {
        "name": "dm_cash",
        "type": "view",
        "definition": "SELECT amount_cent FROM cash_events",
        "columns": [
            {
                "name": "amount_cent",
                "ordinal": 1,
                "data_type": "bigint",
                "nullable": False,
            }
        ],
    }
    legacy = {key: value for key, value in item.items() if key != "definition"}
    assert asset_fingerprint_matches(item, asset_fingerprint(legacy)) is True
    changed = {**item, "definition": "SELECT amount_cent FROM other_events"}
    assert asset_fingerprint_matches(changed, asset_fingerprint(legacy)) is True
    assert asset_fingerprint_matches(changed, asset_fingerprint(item)) is False


def test_mysql_catalog_includes_available_view_definition() -> None:
    columns = [
        (
            "cash_events",
            "table",
            "event_id",
            1,
            "varchar(64)",
            "NO",
            "现金事件",
            "事件标识",
        ),
        (
            "dm_cash",
            "view",
            "amount_cent",
            1,
            "bigint",
            "NO",
            "现金视图",
            "金额",
        ),
    ]
    views = [("dm_cash", "SELECT  amount_cent\nFROM cash_events")]
    raw = _FakeConnection(_mysql_handler(columns=columns, views=views))
    conn = _MySQLConnection(raw)
    items = {item["name"]: item for item in _mysql_catalog(conn, "retail")}

    assert items["cash_events"]["physical_comment"] == "现金事件"
    assert items["cash_events"]["columns"][0]["physical_comment"] == "事件标识"
    assert "definition" not in items["cash_events"]
    assert items["dm_cash"]["definition"] == "SELECT amount_cent FROM cash_events"
    conn.close()
    assert raw.closed is True


def test_mysql_catalog_omits_definition_when_view_query_is_denied() -> None:
    columns = [
        ("dm_cash", "view", "amount_cent", 1, "bigint", "NO", "现金视图", "金额"),
    ]
    raw = _FakeConnection(
        _mysql_handler(
            columns=columns,
            views=[("dm_cash", "SELECT amount_cent FROM cash_events")],
            fail_on="information_schema.views",
        )
    )
    conn = _MySQLConnection(raw)
    items = {item["name"]: item for item in _mysql_catalog(conn, "retail")}

    assert "definition" not in items["dm_cash"]
    assert asset_fingerprint(items["dm_cash"]) == _legacy_fingerprint(items["dm_cash"])
    conn.close()


def test_mysql_connection_closes_previous_cursor() -> None:
    raw = _FakeConnection(_mysql_handler())
    conn = _MySQLConnection(raw)
    first = conn.execute("SELECT 1")
    second = conn.execute("SELECT 2")

    assert first.closed is True
    assert second.closed is False
    conn.close()
    assert second.closed is True
    assert raw.closed is True


def test_mysql_connect_enforces_session_and_transaction_read_only(monkeypatch) -> None:
    import pymysql

    raw = _FakeConnection(_mysql_handler())
    captured: dict = {}
    monkeypatch.setenv(
        "AIYYKF_TEST_MYSQL_DSN",
        "mysql://reader:secret@db.example:3306/retail",
    )
    def fake_connect(**kwargs):
        captured.update(kwargs)
        return raw

    monkeypatch.setattr(pymysql, "connect", fake_connect)

    conn = MySQLConnector(
        secret_ref="AIYYKF_TEST_MYSQL_DSN",
        schema_name="retail",
    )._connect()

    assert captured["autocommit"] is False
    assert [sql for sql, _ in raw.queries[:2]] == [
        "SET SESSION TRANSACTION READ ONLY",
        "START TRANSACTION READ ONLY",
    ]
    conn.close()
    assert raw.closed is True
    assert all(cursor.closed for cursor in raw.cursors)


def test_mysql_connect_fails_closed_when_readonly_setup_fails(monkeypatch) -> None:
    import pymysql

    raw = _FakeConnection(
        _mysql_handler(fail_on="SET SESSION TRANSACTION READ ONLY")
    )
    monkeypatch.setenv(
        "AIYYKF_TEST_MYSQL_DSN",
        "mysql://reader:secret@db.example:3306/retail",
    )
    monkeypatch.setattr(pymysql, "connect", lambda **kwargs: raw)

    with pytest.raises(ConnectorError) as blocked:
        MySQLConnector(
            secret_ref="AIYYKF_TEST_MYSQL_DSN",
            schema_name="retail",
        )._connect()

    assert "secret" not in str(blocked.value)
    assert "RuntimeError" in str(blocked.value)
    assert raw.closed is True
    assert raw.cursors[0].closed is True


def test_mysql_connect_failure_does_not_echo_dsn(monkeypatch) -> None:
    import pymysql

    def fail_connect(**kwargs):
        raise RuntimeError("password=secret host=db.example")

    monkeypatch.setenv(
        "AIYYKF_TEST_MYSQL_DSN",
        "mysql://reader:secret@db.example:3306/retail",
    )
    monkeypatch.setattr(pymysql, "connect", fail_connect)

    with pytest.raises(ConnectorError) as blocked:
        MySQLConnector(
            secret_ref="AIYYKF_TEST_MYSQL_DSN",
            schema_name="retail",
        )._connect()

    assert "secret" not in str(blocked.value)
    assert "RuntimeError" in str(blocked.value)


def test_external_column_names_supports_mysql_dialect() -> None:
    raw = _FakeConnection(
        _mysql_handler(columns=[("event_id",), ("amount_cent",)])
    )
    conn = _ExternalConnection(
        _MySQLConnection(raw),
        "retail",
        dialect="mysql",
    )

    assert conn.column_names("cash_events") == {"event_id", "amount_cent"}
    sql, params = raw.queries[-1]
    assert "%(schema_name)s" in sql
    assert params == {"schema_name": "retail", "table_name": "cash_events"}


def test_external_column_names_keeps_postgres_translation() -> None:
    class _PostgresRecorder:
        def __init__(self) -> None:
            self.queries = []

        def execute(self, sql, params=None):
            self.queries.append((sql, params))
            return self

        def fetchall(self):
            return [("amount_cent",)]

    recorder = _PostgresRecorder()
    conn = _ExternalConnection(recorder, "analytics")

    assert conn.column_names("dm_cash") == {"amount_cent"}
    sql, params = recorder.queries[-1]
    assert "%(schema_name)s" in sql
    assert params == {"schema_name": "analytics", "table_name": "dm_cash"}


def test_doris_accepts_select_only_grants(monkeypatch) -> None:
    import pymysql

    raw = _FakeConnection(_doris_handler())
    captured: dict = {}
    monkeypatch.setenv(
        "AIYYKF_TEST_DORIS_DSN",
        "doris://reader:secret@doris.example:9030/retail",
    )
    def fake_connect(**kwargs):
        captured.update(kwargs)
        return raw

    monkeypatch.setattr(pymysql, "connect", fake_connect)

    result = DorisConnector(
        secret_ref="AIYYKF_TEST_DORIS_DSN",
        schema_name="retail",
    ).test()

    assert result == {"ok": True, "version": "4.0.3"}
    assert captured["autocommit"] is None
    assert raw.queries[0][0] == "SHOW GRANTS"
    assert raw.closed is True


@pytest.mark.parametrize(
    "grants",
    [
        {"database_privs": "internal.retail: Select_priv,Load_priv"},
        {"global_privs": "Admin_priv"},
        {"database_privs": None},
        {"database_privs": "internal.retail: Select_priv,Unknown_priv"},
    ],
)
def test_doris_rejects_non_select_grants(monkeypatch, grants) -> None:
    import pymysql

    raw = _FakeConnection(_doris_handler(**grants))
    monkeypatch.setenv(
        "AIYYKF_TEST_DORIS_DSN",
        "doris://reader:secret@doris.example:9030/retail",
    )
    monkeypatch.setattr(pymysql, "connect", lambda **kwargs: raw)

    with pytest.raises(ConnectorError) as blocked:
        DorisConnector(
            secret_ref="AIYYKF_TEST_DORIS_DSN",
            schema_name="retail",
        )._connect()

    assert "secret" not in str(blocked.value)
    assert raw.closed is True


def test_doris_requires_privilege_columns(monkeypatch) -> None:
    import pymysql

    raw = _FakeConnection(
        _doris_handler(description=(("UserIdentity",), ("Comment",)))
    )
    monkeypatch.setenv(
        "AIYYKF_TEST_DORIS_DSN",
        "doris://reader:secret@doris.example:9030/retail",
    )
    monkeypatch.setattr(pymysql, "connect", lambda **kwargs: raw)

    with pytest.raises(ConnectorError, match="无法确认"):
        DorisConnector(
            secret_ref="AIYYKF_TEST_DORIS_DSN",
            schema_name="retail",
        )._connect()

    assert raw.closed is True


def test_doris_privilege_parser_handles_combined_roles() -> None:
    assert _doris_privileges(
        "internal.information_schema: Select_priv; internal.mysql: Select_priv"
    ) == {"select_priv"}
    assert _doris_privileges("normal: Usage_priv") == {"usage_priv"}
    assert _doris_privileges(
        "internal.retail.dm_cash: Select_priv(amount_cent)"
    ) == {"select_priv"}


def test_admin_connection_payload_accepts_mysql_and_doris(tmp_path) -> None:
    from test_semantic_catalog_admin import _app

    client, csrf = _app(tmp_path)
    for connector, name, secret_ref in (
        ("mysql", "MySQL 连接", "AIYYKF_TEST_MYSQL_DSN"),
        ("doris", "Doris 连接", "AIYYKF_TEST_DORIS_DSN"),
    ):
        response = client.post(
            "/api/admin/workspace/data-connections",
            headers={"X-CSRF-Token": csrf},
            json={
                "name": name,
                "connector": connector,
                "database_name": "retail",
                "schema_name": "retail",
                "secret_ref": secret_ref,
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["connector"] == connector
        assert body["secret_configured"] is True
        assert "secret_ref" not in body
