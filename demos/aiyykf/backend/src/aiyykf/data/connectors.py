"""Read-only database connectors used by the semantic catalog."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse


class ConnectorError(ValueError):
    pass


ACTIVE_DB_CONNECTOR: ContextVar[Any | None] = ContextVar("active_db_connector", default=None)


def normalize_definition(sql: str | None) -> str:
    """Collapse formatting-only differences in stored view DDL."""
    return " ".join(str(sql or "").split())


def asset_fingerprint(item: dict[str, Any]) -> str:
    """Stable hash of one discovered object (name, kind, columns, definition).

    The same function is used when the admin syncs a connection and when the
    query path re-reads the source, so a changed view definition or column
    contract produces a different fingerprint. Comments and display metadata
    are deliberately excluded, and a missing definition is omitted rather
    than hashed as null so fingerprints written by older releases stay valid.
    """
    payload = {
        "name": item.get("name"),
        "type": item.get("type"),
        "columns": [
            {
                "name": column.get("name"),
                "ordinal": column.get("ordinal"),
                "data_type": column.get("data_type"),
                "nullable": column.get("nullable"),
            }
            for column in (item.get("columns") or [])
        ],
    }
    if item.get("definition") is not None:
        payload["definition"] = item["definition"]
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def asset_fingerprint_matches(item: dict[str, Any], expected: str | None) -> bool:
    """Compare a live item, accepting legacy snapshots that had no view DDL."""
    if not expected:
        return False
    if asset_fingerprint(item) == expected:
        return True
    if item.get("definition") is None:
        return False
    without_definition = {
        key: value for key, value in item.items() if key != "definition"
    }
    return asset_fingerprint(without_definition) == expected


def _sqlite_catalog(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    objects = conn.execute(
        "SELECT name,type,sql FROM sqlite_master WHERE type IN ('table','view') "
        "AND name NOT LIKE 'sqlite_%' "
        "ORDER BY CASE type WHEN 'view' THEN 0 ELSE 1 END,name"
    ).fetchall()
    items: list[dict[str, Any]] = []
    for name, kind, ddl in objects:
        item: dict[str, Any] = {
            "name": name,
            "type": kind,
            "columns": [
                {"name": row[1], "ordinal": int(row[0]), "data_type": str(row[2] or ""), "nullable": not bool(row[3])}
                for row in conn.execute('PRAGMA table_info("' + str(name).replace('"', '""') + '")')
            ],
        }
        if kind == "view":
            item["definition"] = normalize_definition(ddl)
        items.append(item)
    return items


_POSTGRES_CATALOG_SQL = """
    SELECT c.table_name,
           CASE WHEN t.table_type='VIEW' THEN 'view' ELSE 'table' END,
           c.column_name, c.ordinal_position, c.data_type, c.is_nullable,
           obj_description(pc.oid, 'pg_class') AS table_comment,
           col_description(pc.oid, a.attnum) AS column_comment
    FROM information_schema.columns c
    JOIN information_schema.tables t
      ON t.table_schema=c.table_schema AND t.table_name=c.table_name
    LEFT JOIN pg_namespace n ON n.nspname=c.table_schema
    LEFT JOIN pg_class pc ON pc.relname=c.table_name AND pc.relnamespace=n.oid
    LEFT JOIN pg_attribute a
      ON a.attrelid=pc.oid AND a.attname=c.column_name AND a.attnum>0
    WHERE c.table_schema=%s AND t.table_type IN ('BASE TABLE','VIEW')
      {filter}
    ORDER BY CASE t.table_type WHEN 'VIEW' THEN 0 ELSE 1 END,c.table_name,c.ordinal_position
"""

_POSTGRES_VIEW_DDL_SQL = """
    SELECT c.relname, pg_get_viewdef(c.oid, true)
    FROM pg_class c
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname=%s AND c.relkind='v'
      {filter}
"""


def _postgres_catalog(conn, schema_name: str, only: set[str] | None = None) -> list[dict[str, Any]]:
    params: list[Any] = [schema_name]
    # The column query and the view-DDL query use different aliases, so build
    # each filter separately instead of string-replacing placeholders.
    column_filter = "AND c.table_name = ANY(%s)" if only is not None else ""
    ddl_filter = "AND c.relname = ANY(%s)" if only is not None else ""
    if only is not None:
        params.append(sorted(only))
    objects: dict[str, dict[str, Any]] = {}
    for name, kind, column, ordinal, data_type, nullable, table_comment, column_comment in conn.execute(
        _POSTGRES_CATALOG_SQL.format(filter=column_filter), tuple(params)
    ):
        item = objects.setdefault(
            str(name),
            {
                "name": str(name),
                "type": str(kind),
                "physical_comment": str(table_comment or ""),
                "columns": [],
            },
        )
        item["columns"].append({
            "name": str(column), "ordinal": int(ordinal), "data_type": str(data_type),
            "nullable": str(nullable).upper() == "YES",
            "physical_comment": str(column_comment or ""),
        })
    ddl_params: list[Any] = [schema_name]
    if only is not None:
        ddl_params.append(sorted(only))
    definitions = {
        str(name): normalize_definition(ddl)
        for name, ddl in conn.execute(
            _POSTGRES_VIEW_DDL_SQL.format(filter=ddl_filter), tuple(ddl_params)
        )
    }
    for name, item in objects.items():
        if item["type"] == "view" and name in definitions:
            item["definition"] = definitions[name]
    return list(objects.values())


_MYSQL_CATALOG_SQL = """
    SELECT t.table_name,
           CASE WHEN t.table_type='VIEW' THEN 'view' ELSE 'table' END,
           c.column_name, c.ordinal_position, c.column_type, c.is_nullable,
           t.table_comment, c.column_comment
    FROM information_schema.columns c
    JOIN information_schema.tables t
      ON t.table_schema=c.table_schema AND t.table_name=c.table_name
    WHERE c.table_schema=%s AND t.table_type IN ('BASE TABLE','VIEW')
      {filter}
    ORDER BY CASE t.table_type WHEN 'VIEW' THEN 0 ELSE 1 END,t.table_name,c.ordinal_position
"""

_MYSQL_VIEW_DDL_SQL = """
    SELECT table_name, view_definition
    FROM information_schema.views
    WHERE table_schema=%s
      {filter}
"""


def _mysql_catalog(conn, schema_name: str, only: set[str] | None = None) -> list[dict[str, Any]]:
    """MySQL/Doris metadata including comments and view definitions.

    MySQL hides information_schema.views without SHOW VIEW, so an unavailable
    definition is left absent instead of failing discovery or inventing a
    structural fingerprint.
    """
    if only is not None and not only:
        return []
    params: list[Any] = [schema_name]
    filter_sql = ""
    if only is not None:
        filter_sql = "AND c.table_name IN (" + ",".join(["%s"] * len(only)) + ")"
        params.extend(sorted(only))
    objects: dict[str, dict[str, Any]] = {}
    for name, kind, column, ordinal, data_type, nullable, table_comment, column_comment in conn.execute(
        _MYSQL_CATALOG_SQL.format(filter=filter_sql), tuple(params)
    ):
        item = objects.setdefault(
            str(name),
            {
                "name": str(name),
                "type": str(kind),
                "physical_comment": str(table_comment or ""),
                "columns": [],
            },
        )
        item["columns"].append({
            "name": str(column),
            "ordinal": int(ordinal),
            "data_type": str(data_type),
            "nullable": str(nullable).upper() == "YES",
            "physical_comment": str(column_comment or ""),
        })
    ddl_filter = ""
    ddl_params: list[Any] = [schema_name]
    if only is not None:
        ddl_filter = "AND table_name IN (" + ",".join(["%s"] * len(only)) + ")"
        ddl_params.extend(sorted(only))
    try:
        definitions = {
            str(name): normalize_definition(ddl)
            for name, ddl in conn.execute(
                _MYSQL_VIEW_DDL_SQL.format(filter=ddl_filter), tuple(ddl_params)
            )
            if ddl is not None
        }
    except Exception:
        definitions = {}
    for name, item in objects.items():
        if item["type"] == "view" and name in definitions:
            item["definition"] = definitions[name]
    return list(objects.values())


class _ExternalConnection:
    dialect = "postgres"
    supports_explain_plan = False

    def __init__(
        self,
        conn,
        schema_name: str,
        expected_fingerprints: dict[str, str] | None = None,
        *,
        watermark_config: dict[str, str] | None = None,
        probe_factory=None,
        dialect: str = "postgres",
    ):
        self._conn = conn
        self.schema_name = schema_name
        self.expected_fingerprints = dict(expected_fingerprints or {})
        self.watermark_config = dict(watermark_config or {})
        self._probe_factory = probe_factory
        self.dialect = dialect

    def execute(self, sql: str, params=None):
        # psycopg uses %-style placeholders, so literal percent signs in the
        # compiled SQL (LIKE 'test-%') must be doubled. Protect the named
        # placeholders first, then escape %, then restore %(name)s.
        names: dict[str, str] = {}

        def _protect(match: re.Match[str]) -> str:
            name = match.group(1)
            token = f"\x00{name}\x00"
            names[token] = f"%({name})s"
            return token

        translated = re.sub(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)", _protect, sql)
        translated = translated.replace("%", "%%")
        for token, placeholder in names.items():
            translated = translated.replace(token, placeholder)
        return self._conn.execute(translated, params or {})

    def column_names(self, table: str) -> set[str]:
        rows = self.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema=:schema_name AND table_name=:table_name",
            {"schema_name": self.schema_name, "table_name": table},
        ).fetchall()
        return {str(row[0]) for row in rows}

    def asset_fingerprint_drift(self, names: set[str]) -> dict[str, str]:
        """Compare live view/table structure with the published snapshot."""
        checked = {name for name in names if name in self.expected_fingerprints}
        if not checked:
            return {}
        catalog = _mysql_catalog if self.dialect in {"mysql", "doris"} else _postgres_catalog
        live = {
            item["name"]: item
            for item in catalog(self._conn, self.schema_name, checked)
        }
        return {
            name: "来源视图定义或字段结构已变化"
            for name in sorted(checked)
            if name not in live
            or not asset_fingerprint_matches(
                live[name], self.expected_fingerprints.get(name)
            )
        }

    def watermark_value(self) -> str | None:
        """Read the configured freshness column on an isolated probe.

        The probe is deliberately separate from the query connection: a bad
        watermark column must not abort the main read-only transaction.
        """
        view = str(self.watermark_config.get("view") or "")
        column = str(self.watermark_config.get("column") or "")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", view) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*", column
        ):
            return None
        probe = self._probe_factory() if self._probe_factory is not None else self._conn
        try:
            value = probe.execute(f"SELECT MAX({column}) FROM {view}").fetchone()[0]
            if value is None:
                return None
            return value.isoformat() if hasattr(value, "isoformat") else str(value)
        except Exception:
            return None
        finally:
            if probe is not self._conn:
                probe.close()

    def set_progress_handler(self, *_args, **_kwargs):
        return None

    def close(self):
        self._conn.close()


class _MySQLConnection:
    """Small adapter so MySQL/Doris expose the same execute() contract as psycopg."""

    def __init__(self, conn):
        self._conn = conn
        self._cursor = None

    @staticmethod
    def _close_cursor(cursor) -> None:
        if cursor is None:
            return
        try:
            cursor.close()
        except Exception:
            pass

    def execute(self, sql: str, params=None):
        self._close_cursor(self._cursor)
        self._cursor = None
        cursor = self._conn.cursor()
        try:
            cursor.execute(sql, params if params is not None else None)
        except BaseException:
            self._close_cursor(cursor)
            raise
        self._cursor = cursor
        return cursor

    def close(self):
        self._close_cursor(self._cursor)
        self._cursor = None
        self._conn.close()


def _parse_mysql_dsn(dsn: str) -> dict[str, Any]:
    parsed = urlparse(dsn)
    if parsed.scheme not in {"mysql", "doris", "mysql+pymysql"}:
        raise ConnectorError("MySQL/Doris 连接串必须使用 mysql:// 或 doris://")
    database = (parsed.path or "").lstrip("/")
    if not parsed.hostname or not parsed.username or not database:
        raise ConnectorError("MySQL/Doris 连接串缺少 host、user 或 database")
    query = dict(
        item.split("=", 1)
        for item in (parsed.query or "").split("&")
        if "=" in item
    )
    return {
        "host": parsed.hostname,
        "port": int(parsed.port or 3306),
        "user": unquote(parsed.username),
        "password": unquote(parsed.password or ""),
        "database": unquote(database),
        "charset": query.get("charset", "utf8mb4"),
    }


class MySQLConnector:
    connector = "mysql"
    dialect = "mysql"
    _autocommit = False

    def __init__(self, *, secret_ref: str, schema_name: str | None = None):
        self.secret_ref = secret_ref
        self.schema_name = schema_name or ""
        self.watermark_config: dict[str, str] = {}

    @property
    def dsn(self) -> str:
        value = os.environ.get(self.secret_ref)
        if not value:
            raise ConnectorError(
                f"服务端未配置 {self._engine_name()} 密钥引用"
            )
        return value

    def _connect(self) -> _MySQLConnection:
        try:
            import pymysql
        except ImportError as exc:
            raise ConnectorError("服务端缺少 PyMySQL 驱动") from exc
        try:
            cfg = _parse_mysql_dsn(self.dsn)
        except ConnectorError:
            raise
        except Exception as exc:
            raise ConnectorError(
                f"{self._engine_name()} 连接串无效（{type(exc).__name__}）"
            ) from None
        try:
            conn = pymysql.connect(
                host=cfg["host"],
                port=cfg["port"],
                user=cfg["user"],
                password=cfg["password"],
                database=cfg["database"],
                charset=cfg["charset"],
                connect_timeout=10,
                read_timeout=30,
                write_timeout=10,
                autocommit=self._autocommit,
            )
        except Exception as exc:
            raise ConnectorError(
                f"{self._engine_name()} 连接失败（{type(exc).__name__}）"
            ) from None
        wrapped = _MySQLConnection(conn)
        try:
            self._enforce_readonly(wrapped)
        except ConnectorError:
            try:
                wrapped.close()
            except Exception:
                pass
            raise
        except Exception as exc:
            try:
                wrapped.close()
            except Exception:
                pass
            raise ConnectorError(
                f"{self._engine_name()} 只读校验失败（{type(exc).__name__}）"
            ) from None
        return wrapped

    def _engine_name(self) -> str:
        return "Doris" if self.connector == "doris" else "MySQL"

    def _enforce_readonly(self, conn) -> None:
        conn.execute("SET SESSION TRANSACTION READ ONLY")
        conn.execute("START TRANSACTION READ ONLY")

    def _schema(self) -> str:
        return self.schema_name or _parse_mysql_dsn(self.dsn)["database"]

    def test(self) -> dict[str, Any]:
        conn = self._connect()
        try:
            version = conn.execute("SELECT VERSION()").fetchone()[0]
            conn.execute("SELECT 1").fetchone()
        except ConnectorError:
            raise
        except Exception as exc:
            raise ConnectorError(
                f"{self._engine_name()} 连接测试失败（{type(exc).__name__}）"
            ) from None
        finally:
            conn.close()
        return {"ok": True, "version": str(version)}

    def discover(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            return _mysql_catalog(conn, self._schema())
        except ConnectorError:
            raise
        except Exception as exc:
            raise ConnectorError(
                f"{self._engine_name()} 元数据读取失败（{type(exc).__name__}）"
            ) from None
        finally:
            conn.close()

    def open_readonly(self):
        conn = self._connect()
        return _ExternalConnection(
            conn,
            self._schema(),
            getattr(self, "expected_asset_fingerprints", None),
            watermark_config=getattr(self, "watermark_config", None),
            probe_factory=self._connect,
            dialect=self.dialect,
        )

    def watermark_value(self) -> str | None:
        conn = self.open_readonly()
        try:
            return conn.watermark_value()
        finally:
            conn.close()


class DorisConnector(MySQLConnector):
    connector = "doris"
    dialect = "doris"
    _autocommit = None
    _READONLY_PRIVILEGES = {"select_priv", "usage_priv", "show_view_priv"}

    def _enforce_readonly(self, conn) -> None:
        cursor = conn.execute("SHOW GRANTS")
        description = getattr(cursor, "description", None) or ()
        columns = [str(column[0]).lower() for column in description]
        privilege_indexes = [
            index for index, name in enumerate(columns) if name.endswith("privs")
        ]
        rows = cursor.fetchall()
        if not privilege_indexes:
            raise ConnectorError("Doris 无法确认连接账号的只读权限")
        has_select = False
        for row in rows:
            for index in privilege_indexes:
                if index >= len(row):
                    continue
                for privilege in _doris_privileges(row[index]):
                    if privilege == "select_priv":
                        has_select = True
                    if privilege not in self._READONLY_PRIVILEGES:
                        raise ConnectorError(
                            "Doris 连接账号包含写权限，已拒绝只读连接"
                        )
        if not has_select:
            raise ConnectorError("Doris 连接账号缺少 SELECT 权限")


def _doris_privileges(value: Any) -> set[str]:
    privileges: set[str] = set()
    for group in str(value or "").split(";"):
        _, separator, tail = group.partition(":")
        for privilege in (tail if separator else group).split(","):
            normalized = privilege.strip().lower().split("(", 1)[0].strip()
            if normalized and normalized != "null":
                privileges.add(normalized)
    return privileges


class SQLiteConnector:
    connector = "sqlite"

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.watermark_config: dict[str, str] = {}

    def test(self) -> dict[str, Any]:
        if not self.path.is_file():
            raise ConnectorError("SQLite 数据文件不存在")
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ConnectorError("SQLite quick_check 未通过")
            version = sqlite3.sqlite_version
        return {"ok": True, "version": version}

    def discover(self) -> list[dict[str, Any]]:
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            return _sqlite_catalog(conn)

    def watermark_value(self) -> str | None:
        view = str(self.watermark_config.get("view") or "")
        column = str(self.watermark_config.get("column") or "")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", view) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*", column
        ):
            return None
        try:
            with closing(
                sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as conn:
                value = conn.execute(f"SELECT MAX({column}) FROM {view}").fetchone()[0]
            return None if value is None else str(value)
        except sqlite3.Error:
            return None

    def open_readonly(self):
        conn = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        return conn


class PostgresConnector:
    connector = "postgres"

    def __init__(
        self,
        *,
        secret_ref: str,
        schema_name: str = "public",
        sslmode: str = "prefer",
    ):
        self.secret_ref = secret_ref
        self.schema_name = schema_name or "public"
        self.sslmode = sslmode or "prefer"
        self.watermark_config: dict[str, str] = {}

    @property
    def dsn(self) -> str:
        value = os.environ.get(self.secret_ref)
        if not value:
            raise ConnectorError("服务端未配置 PostgreSQL 密钥引用")
        return value

    def _connect(self):
        try:
            import psycopg
        except ImportError as exc:
            raise ConnectorError("服务端缺少 PostgreSQL 驱动") from exc
        conn = psycopg.connect(
            self.dsn,
            connect_timeout=10,
            sslmode=self.sslmode,
            options=f"-c search_path={self.schema_name}",
        )
        conn.read_only = True
        return conn

    def test(self) -> dict[str, Any]:
        with self._connect() as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
            conn.execute("SELECT 1").fetchone()
        return {"ok": True, "version": str(version)}

    def discover(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return _postgres_catalog(conn, self.schema_name)

    def open_readonly(self):
        conn = self._connect()
        conn.execute("SET TRANSACTION READ ONLY")
        return _ExternalConnection(
            conn,
            self.schema_name,
            getattr(self, "expected_asset_fingerprints", None),
            watermark_config=getattr(self, "watermark_config", None),
            probe_factory=self._connect,
        )

    def watermark_value(self) -> str | None:
        conn = self.open_readonly()
        try:
            return conn.watermark_value()
        finally:
            conn.close()
