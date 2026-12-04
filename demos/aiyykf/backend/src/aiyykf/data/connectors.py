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
    contract produces a different fingerprint.
    """
    raw = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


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
           c.column_name, c.ordinal_position, c.data_type, c.is_nullable
    FROM information_schema.columns c
    JOIN information_schema.tables t
      ON t.table_schema=c.table_schema AND t.table_name=c.table_name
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
    for name, kind, column, ordinal, data_type, nullable in conn.execute(
        _POSTGRES_CATALOG_SQL.format(filter=column_filter), tuple(params)
    ):
        item = objects.setdefault(str(name), {"name": str(name), "type": str(kind), "columns": []})
        item["columns"].append({
            "name": str(column), "ordinal": int(ordinal), "data_type": str(data_type),
            "nullable": str(nullable).upper() == "YES",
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
    ):
        self._conn = conn
        self.schema_name = schema_name
        self.expected_fingerprints = dict(expected_fingerprints or {})
        self.watermark_config = dict(watermark_config or {})
        self._probe_factory = probe_factory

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
        rows = self._conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s",
            (self.schema_name, table),
        ).fetchall()
        return {str(row[0]) for row in rows}

    def asset_fingerprint_drift(self, names: set[str]) -> dict[str, str]:
        """Compare live view/table structure with the published snapshot."""
        checked = {name for name in names if name in self.expected_fingerprints}
        if not checked:
            return {}
        live = {
            item["name"]: asset_fingerprint(item)
            for item in _postgres_catalog(self._conn, self.schema_name, checked)
        }
        return {
            name: "来源视图定义或字段结构已变化"
            for name in sorted(checked)
            if live.get(name) != self.expected_fingerprints.get(name)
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


class SQLiteConnector:
    connector = "sqlite"

    def __init__(self, path: Path | str):
        self.path = Path(path)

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
