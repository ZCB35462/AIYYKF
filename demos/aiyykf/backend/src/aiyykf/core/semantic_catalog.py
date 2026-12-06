"""Persisted data-connection and semantic-catalog control plane.

P1 intentionally supports the built-in SQLite dataset only. The connection is
still represented explicitly so the admin workflow and publication contract do
not depend on a hidden global database path.
"""

from __future__ import annotations

import hashlib
import copy
import json
import os
import re
import sqlite3
import tempfile
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from ..analysis.catalog import MetricCatalog, catalog_from_data, load_catalog
from ..analysis.semantic_registry import (
    SemanticRegistryError,
    load_semantic_model,
    semantic_model_path,
)
from ..core.assets import catalog_path, resolve_asset_dir
from ..core.data_products import load_data_products
from ..data.connectors import (
    ConnectorError,
    DorisConnector,
    MySQLConnector,
    PostgresConnector,
    SQLiteConnector,
    asset_fingerprint,
    asset_fingerprint_matches,
)
from .state_db import state_connection

BUILTIN_CONNECTION_ID = "local-demo"
BUILTIN_MODEL_ID = "semantic-cash-v1"
_IDENT = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")


def _demo_metadata() -> dict[str, Any]:
    """Curated table/column metadata for SQLite, which has no native comments."""
    path = resolve_asset_dir("catalogs", "table-metadata-v1.yaml")
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _enrich_discovered(item: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """Merge DB comments with curated display names without overwriting either."""
    obj_meta = (metadata.get("objects") or {}).get(item.get("name")) or {}
    item["display_name"] = str(obj_meta.get("display_name") or item.get("display_name") or "")
    item["physical_comment"] = str(item.get("physical_comment") or "")
    item["description"] = str(
        obj_meta.get("description")
        or item.get("description")
        or item["physical_comment"]
        or ""
    )
    item["grain"] = str(obj_meta.get("grain") or item.get("grain") or "")
    column_meta = obj_meta.get("columns") or {}
    if not column_meta:
        source_name = {
            "dm_cash": "cash_events",
            "dm_cash_daily": "ads_cash_daily",
            "dm_inventory": "inventory_events",
            "dm_inventory_daily": "ads_inventory_daily",
        }.get(str(item.get("name")))
        if source_name:
            column_meta = (
                (metadata.get("objects") or {}).get(source_name, {}).get("columns") or {}
            )
    for column in item.get("columns") or []:
        meta = column_meta.get(column.get("name")) or {}
        column["display_name"] = str(meta.get("display_name") or column.get("display_name") or "")
        column["physical_comment"] = str(column.get("physical_comment") or "")
        column["description"] = str(
            meta.get("description")
            or column.get("description")
            or column["physical_comment"]
            or ""
        )
        column["semantic_role"] = str(meta.get("semantic_role") or column.get("semantic_role") or "")
        column["unit"] = str(meta.get("unit") or column.get("unit") or "")
    return item


class SemanticCatalogError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _annotated(value: Any) -> bool:
    return bool(str(value or "").strip())


def _sha_json(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _watermark_from_config(raw: str | None) -> dict[str, str] | None:
    try:
        config = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    watermark = config.get("watermark") if isinstance(config, dict) else None
    if not isinstance(watermark, dict):
        return None
    view = str(watermark.get("view") or "").strip()
    column = str(watermark.get("column") or "").strip()
    return {"view": view, "column": column} if view and column else None


def _dataset_freshness_from_config(raw: str | None, model_id: str) -> dict[str, str] | None:
    try:
        config = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    if not isinstance(config, dict):
        return None
    per_dataset = config.get("freshness_by_model")
    item = per_dataset.get(model_id) if isinstance(per_dataset, dict) else None
    if not isinstance(item, dict):
        return _watermark_from_config(raw)
    view = str(item.get("view") or "").strip()
    column = str(item.get("column") or "").strip()
    return {"view": view, "column": column} if view and column else None


def _sslmode_from_config(raw: str | None) -> str:
    try:
        config = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return "prefer"
    value = str(config.get("sslmode") or "prefer") if isinstance(config, dict) else "prefer"
    return value if value in {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"} else "prefer"


class SemanticCatalogStore:
    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.lock = threading.RLock()
        self._initialize()

    @staticmethod
    def _check_revision(conn, expected):
        row = conn.execute("SELECT revision FROM semantic_models WHERE model_id=?", (BUILTIN_MODEL_ID,)).fetchone()
        if row is None or row[0] != expected:
            raise SemanticCatalogError("REVISION_MISMATCH", "配置已变化，请刷新后重试")

    @staticmethod
    def _advance(conn):
        conn.execute("UPDATE semantic_models SET revision=revision+1,status='draft',updated_at=? WHERE model_id=?",
                     (_now(), BUILTIN_MODEL_ID))

    def _validate_definition(self, key, kind, definition):
        from ..data.dm_views import _VIEW_COLUMNS
        if kind not in {"metric", "dimension"} or not _IDENT.fullmatch(key):
            raise SemanticCatalogError("INVALID_DEFINITION", "业务标识无效")
        if kind == "metric" and not re.fullmatch(r"M\d{2}", key):
            raise SemanticCatalogError("INVALID_DEFINITION", "指标编号须为 M 加两位数字")
        operator = definition.get("operator")
        if operator in {"derived_subtract", "derived_divide"}:
            bases = list(definition.get("bases") or [])
            if operator == "derived_subtract" and key == "M03" and bases == ["M01", "M02"]:
                return
            if operator == "derived_divide" and key == "M06" and bases == ["M01", "M04"]:
                return
            raise SemanticCatalogError(
                "INVALID_DEFINITION",
                "派生指标只支持 M03=M01-M02 与 M06=M01/M04",
            )
        source = definition.get("source_view", "dm_cash")
        column = definition.get("source_column") or definition.get("column")
        if source not in _VIEW_COLUMNS or column not in _VIEW_COLUMNS[source]:
            raise SemanticCatalogError("INVALID_DEFINITION", "请从已注册视图选择真实字段")
        if kind == "dimension":
            if definition.get("type", "string") not in {"string", "date"}:
                raise SemanticCatalogError("INVALID_DEFINITION", "维度类型不支持")
            return
        if definition.get("operator") not in {"sum", "count", "distinct_by_key"}:
            raise SemanticCatalogError("INVALID_DEFINITION", "本批支持求和、计数和去重计数")
        unit = definition.get("unit", "cent" if column == "amount_cent" else "count")
        if unit not in {"cent", "count", "qty", "件", "单", "人"}:
            raise SemanticCatalogError("INVALID_DEFINITION", "单位不支持")
        if definition.get("operator") == "sum" and column not in {"amount_cent", "qty"}:
            raise SemanticCatalogError("INVALID_DEFINITION", "只有金额或数量字段可以求和")
        if definition.get("operator") == "sum" and column == "amount_cent" and unit != "cent":
            raise SemanticCatalogError("INVALID_DEFINITION", "金额字段以分存储，请选择金额（元）展示")
        if definition.get("operator") != "sum" and unit == "cent":
            raise SemanticCatalogError("INVALID_DEFINITION", "计数指标请选择笔、件或人作为单位")
        if definition.get("operator") == "distinct_by_key" and column not in {"source_ref", "event_id"}:
            raise SemanticCatalogError("INVALID_DEFINITION", "去重计数须选择单据或事件标识")
        allowed_events = {"payment", "refund"} if source == "dm_cash" else {
            "receipt", "fulfillment", "return_receipt", "supplier_return", "count_loss", "damage", "transfer_out", "transfer_in"}
        if set(definition.get("event_types") or ()) - allowed_events:
            raise SemanticCatalogError("INVALID_DEFINITION", "事件筛选值不在所选视图范围内")

    def create_field(self, payload, *, expected_revision):
        payload = dict(payload)
        key, kind = payload.pop("field_key"), payload.pop("kind")
        name = str(payload.pop("display_name")).strip()
        description = str(payload.pop("description", "")).strip()
        if not name:
            raise SemanticCatalogError("INVALID_DEFINITION", "业务名称不能为空")
        self._validate_definition(key, kind, payload)
        if kind == "dimension":
            payload["column"] = payload.pop("source_column")
        else:
            payload["metric_id"] = key
            payload["custom"] = True
        with state_connection(self.db_path, write=True) as conn:
            self._check_revision(conn, expected_revision)
            if conn.execute("SELECT 1 FROM semantic_fields WHERE model_id=? AND field_key=?", (BUILTIN_MODEL_ID, key)).fetchone():
                raise SemanticCatalogError("FIELD_EXISTS", "业务标识已存在")
            self._insert_field(conn, model_id=BUILTIN_MODEL_ID, field_key=key, kind=kind,
                display_name=name, description=description,
                source_column=payload.get("source_column") or payload.get("column"), definition=payload, now=_now())
            self._advance(conn)
        return self.view_field(key)

    def update_column(self, asset, column, *, payload, expected_revision):
        allowed = {"exposed", "display_name", "description", "semantic_role", "unit"}
        unknown = sorted(set(payload) - allowed)
        if unknown:
            raise SemanticCatalogError(
                "INVALID_COLUMN_UPDATE", f"不支持字段属性 {unknown}"
            )
        if not payload:
            raise SemanticCatalogError("INVALID_COLUMN_UPDATE", "没有需要保存的字段属性")
        exposed = payload.get("exposed")
        with state_connection(self.db_path, write=True) as conn:
            self._check_revision(conn, expected_revision)
            if exposed is True and asset not in {"dm_cash", "dm_cash_daily", "dm_inventory"}:
                raise SemanticCatalogError("NON_DM_SOURCE", "只能配置受控视图的字段")
            model = conn.execute(
                "SELECT connection_id FROM semantic_models WHERE model_id=?",
                (BUILTIN_MODEL_ID,),
            ).fetchone()
            connection_id = model["connection_id"] if model is not None else BUILTIN_CONNECTION_ID
            asset_id = f"{connection_id}:{asset}"
            field = conn.execute(
                "SELECT pii_level FROM data_columns WHERE asset_id=? AND column_name=?",
                (asset_id, column),
            ).fetchone()
            if field is None:
                raise SemanticCatalogError("COLUMN_NOT_FOUND", "字段不存在，请同步结构")
            if exposed is True and int(field["pii_level"] or 0) > 0:
                raise SemanticCatalogError(
                    "SENSITIVE_COLUMN", "敏感字段不能开放给经营分析或导出"
                )
            updates: list[str] = []
            values: list[Any] = []
            for key in ("display_name", "description", "semantic_role", "unit"):
                if key in payload:
                    updates.append(f"{key}=?")
                    values.append(str(payload[key] or "").strip())
            if exposed is not None:
                updates.append("exposed=?")
                values.append(int(bool(exposed)))
            changed = conn.execute(
                f"UPDATE data_columns SET {', '.join(updates)} "
                "WHERE asset_id=? AND column_name=?",
                (*values, asset_id, column),
            )
            if changed.rowcount != 1:
                raise SemanticCatalogError("COLUMN_NOT_FOUND", "字段不存在，请同步结构")
            self._advance(conn)
        return {"column_name": column, **payload}

    def set_column_sensitivity(
        self,
        asset: str,
        column: str,
        *,
        level: int,
        masking: bool = True,
        expected_revision: int,
    ) -> dict[str, Any]:
        if level not in {0, 1, 2}:
            raise SemanticCatalogError("INVALID_SENSITIVITY", "敏感级别只能是 0、1 或 2")
        with state_connection(self.db_path, write=True) as conn:
            self._check_revision(conn, expected_revision)
            if asset not in {"dm_cash", "dm_cash_daily", "dm_inventory"}:
                raise SemanticCatalogError("NON_DM_SOURCE", "只能配置受控视图的字段")
            model = conn.execute(
                "SELECT connection_id FROM semantic_models WHERE model_id=?",
                (BUILTIN_MODEL_ID,),
            ).fetchone()
            connection_id = model["connection_id"] if model is not None else BUILTIN_CONNECTION_ID
            if level > 0:
                active = conn.execute(
                    """
                    SELECT snapshot_json FROM semantic_releases
                    WHERE model_id=? AND runtime_active=1
                    ORDER BY published_at DESC LIMIT 1
                    """,
                    (BUILTIN_MODEL_ID,),
                ).fetchone()
                if active is not None:
                    snapshot = json.loads(active["snapshot_json"] or "{}")
                    used_metrics = [
                        str(binding.get("metric_id"))
                        for binding in snapshot.get("metric_bindings") or []
                        if binding.get("source_view") == asset
                        and binding.get("source_column") == column
                    ]
                    used_dimensions = [
                        str(name)
                        for name, definition in (snapshot.get("dimensions") or {}).items()
                        if isinstance(definition, dict) and definition.get("column") == column
                    ]
                    if used_metrics or used_dimensions:
                        names = "、".join(sorted(used_metrics + used_dimensions))
                        raise SemanticCatalogError(
                            "SENSITIVE_COLUMN_IN_USE",
                            f"字段仍被活动发布使用（{names}），请先停用并发布新版本",
                        )
            changed = conn.execute(
                """
                UPDATE data_columns
                SET pii_level=?,pii_masking=?,exposed=CASE WHEN ?>0 THEN 0 ELSE exposed END
                WHERE asset_id=? AND column_name=?
                """,
                (level, int(masking), level, f"{connection_id}:{asset}", column),
            )
            if changed.rowcount != 1:
                raise SemanticCatalogError("COLUMN_NOT_FOUND", "字段不存在，请同步结构")
            self._advance(conn)
        return {"column_name": column, "pii_level": level, "pii_masking": masking}

    def open_column_masking(self, *, asset: str, columns: set[str]) -> dict[str, dict[str, int | bool]]:
        """Return masking policy for every column used in an open record result."""
        with state_connection(self.db_path) as conn:
            model = conn.execute(
                "SELECT connection_id FROM semantic_models WHERE model_id=?", (BUILTIN_MODEL_ID,)
            ).fetchone()
            connection_id = model["connection_id"] if model else BUILTIN_CONNECTION_ID
            rows = conn.execute(
                f"SELECT column_name,pii_level,pii_masking FROM data_columns "
                f"WHERE asset_id=? AND column_name IN ({','.join('?' for _ in columns)})",
                (f"{connection_id}:{asset}", *columns),
            ).fetchall() if columns else []
        return {
            str(row["column_name"]): {"level": int(row["pii_level"]), "masking": bool(row["pii_masking"])}
            for row in rows
        }

    def active_snapshot(self):
        with state_connection(self.db_path) as conn:
            row = conn.execute("SELECT release_id,snapshot_json FROM semantic_releases WHERE runtime_active=1 ORDER BY rowid DESC LIMIT 1").fetchone()
        return (row["release_id"], json.loads(row["snapshot_json"])) if row else (None, None)

    def active_catalog(self):
        snapshot = self.active_snapshot()[1]
        return snapshot.get("catalog") if snapshot else None

    def _initialize(self) -> None:
        with state_connection(self.db_path, write=True) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS data_connections (
                    connection_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    connector TEXT NOT NULL,
                    database_name TEXT NOT NULL,
                    schema_name TEXT,
                    secret_ref TEXT,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    readonly INTEGER NOT NULL DEFAULT 1,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL,
                    last_tested_at TEXT,
                    last_error TEXT,
                    engine_version TEXT,
                    revision INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS data_assets (
                    asset_id TEXT PRIMARY KEY,
                    connection_id TEXT NOT NULL REFERENCES data_connections(connection_id),
                    name TEXT NOT NULL,
                    object_type TEXT NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    physical_comment TEXT NOT NULL DEFAULT '',
                    grain TEXT NOT NULL DEFAULT '',
                    exposed INTEGER NOT NULL DEFAULT 0,
                    row_estimate INTEGER,
                    schema_hash TEXT NOT NULL,
                    synced_at TEXT NOT NULL,
                    UNIQUE(connection_id, name)
                );
                CREATE TABLE IF NOT EXISTS data_columns (
                    asset_id TEXT NOT NULL REFERENCES data_assets(asset_id),
                    column_name TEXT NOT NULL,
                    ordinal INTEGER NOT NULL,
                    data_type TEXT NOT NULL,
                    nullable INTEGER NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    physical_comment TEXT NOT NULL DEFAULT '',
                    semantic_role TEXT NOT NULL DEFAULT '',
                    unit TEXT NOT NULL DEFAULT '',
                    exposed INTEGER NOT NULL DEFAULT 1,
                    pii_level INTEGER NOT NULL DEFAULT 0,
                    pii_masking INTEGER NOT NULL DEFAULT 1,
                    schema_hash TEXT NOT NULL,
                    PRIMARY KEY(asset_id, column_name)
                );
                CREATE TABLE IF NOT EXISTS semantic_models (
                    model_id TEXT PRIMARY KEY,
                    connection_id TEXT NOT NULL DEFAULT 'local-demo',
                    name TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    source_asset_id TEXT NOT NULL REFERENCES data_assets(asset_id),
                    scope_field TEXT NOT NULL DEFAULT 'region',
                    status TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS semantic_fields (
                    field_id TEXT PRIMARY KEY,
                    model_id TEXT NOT NULL REFERENCES semantic_models(model_id),
                    field_key TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK(kind IN ('metric','dimension')),
                    display_name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    source_column TEXT,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    definition_json TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL,
                    UNIQUE(model_id, field_key)
                );
                CREATE TABLE IF NOT EXISTS semantic_releases (
                    release_id TEXT PRIMARY KEY,
                    model_id TEXT NOT NULL REFERENCES semantic_models(model_id),
                    model_revision INTEGER NOT NULL,
                    fingerprint TEXT NOT NULL,
                    state TEXT NOT NULL,
                    runtime_active INTEGER NOT NULL DEFAULT 0,
                    published_by TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    snapshot_json TEXT NOT NULL,
                    previous_release_id TEXT
                );
                CREATE INDEX IF NOT EXISTS semantic_releases_active
                    ON semantic_releases(model_id, runtime_active, published_at);
                CREATE TABLE IF NOT EXISTS data_scope_rules (
                    rule_id TEXT PRIMARY KEY,
                    model_id TEXT NOT NULL REFERENCES semantic_models(model_id),
                    scope_value TEXT NOT NULL,
                    field_key TEXT NOT NULL,
                    field_value TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(model_id, scope_value, field_key, field_value)
                );
                CREATE INDEX IF NOT EXISTS data_scope_rules_model
                    ON data_scope_rules(model_id, enabled, scope_value);
                CREATE TABLE IF NOT EXISTS data_source_checks (
                    check_id TEXT PRIMARY KEY,
                    model_id TEXT NOT NULL,
                    connection_id TEXT NOT NULL,
                    checked_at TEXT NOT NULL,
                    ok INTEGER NOT NULL,
                    result_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS data_source_checks_model
                    ON data_source_checks(model_id, checked_at);
                CREATE TABLE IF NOT EXISTS data_health_issues (
                    issue_id TEXT PRIMARY KEY,
                    model_id TEXT NOT NULL,
                    connection_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    assignee TEXT,
                    note TEXT,
                    opened_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    UNIQUE(model_id, connection_id, kind)
                );
                CREATE INDEX IF NOT EXISTS data_health_issues_status
                    ON data_health_issues(model_id, status, last_seen_at);
                CREATE TABLE IF NOT EXISTS data_health_issue_events (
                    event_id TEXT PRIMARY KEY,
                    issue_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    actor TEXT,
                    note TEXT,
                    created_at TEXT NOT NULL,
                    details_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS data_health_issue_events_issue
                    ON data_health_issue_events(issue_id, created_at);
                CREATE TABLE IF NOT EXISTS data_health_policy (
                    model_id TEXT PRIMARY KEY,
                    overdue_hours INTEGER NOT NULL DEFAULT 24,
                    escalation_hours INTEGER NOT NULL DEFAULT 48,
                    notification_channel TEXT NOT NULL DEFAULT 'in_app',
                    notification_format TEXT NOT NULL DEFAULT 'generic',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS data_health_notifications (
                    notification_id TEXT PRIMARY KEY,
                    issue_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    next_attempt_at TEXT NOT NULL,
                    sent_at TEXT
                );
                CREATE INDEX IF NOT EXISTS data_health_notifications_pending
                    ON data_health_notifications(status, next_attempt_at, created_at);
                """
            )
            connection_columns = {r[1] for r in conn.execute("PRAGMA table_info(data_connections)")}
            for name, definition in (
                ("schema_name", "TEXT"),
                ("secret_ref", "TEXT"),
                ("config_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("engine_version", "TEXT"),
                ("enabled", "INTEGER NOT NULL DEFAULT 1"),
            ):
                if name not in connection_columns:
                    conn.execute(f"ALTER TABLE data_connections ADD COLUMN {name} {definition}")
            model_columns = {r[1] for r in conn.execute("PRAGMA table_info(semantic_models)")}
            if "connection_id" not in model_columns:
                conn.execute("ALTER TABLE semantic_models ADD COLUMN connection_id TEXT NOT NULL DEFAULT 'local-demo'")
            if "scope_field" not in model_columns:
                conn.execute("ALTER TABLE semantic_models ADD COLUMN scope_field TEXT NOT NULL DEFAULT 'region'")
            asset_columns = {r[1] for r in conn.execute("PRAGMA table_info(data_assets)")}
            for name, definition in (
                ("display_name", "TEXT NOT NULL DEFAULT ''"),
                ("description", "TEXT NOT NULL DEFAULT ''"),
                ("physical_comment", "TEXT NOT NULL DEFAULT ''"),
                ("grain", "TEXT NOT NULL DEFAULT ''"),
            ):
                if name not in asset_columns:
                    conn.execute(f"ALTER TABLE data_assets ADD COLUMN {name} {definition}")
            column_columns = {r[1] for r in conn.execute("PRAGMA table_info(data_columns)")}
            for name, definition in (
                ("display_name", "TEXT NOT NULL DEFAULT ''"),
                ("description", "TEXT NOT NULL DEFAULT ''"),
                ("physical_comment", "TEXT NOT NULL DEFAULT ''"),
                ("semantic_role", "TEXT NOT NULL DEFAULT ''"),
                ("unit", "TEXT NOT NULL DEFAULT ''"),
                ("pii_level", "INTEGER NOT NULL DEFAULT 0"),
                ("pii_masking", "INTEGER NOT NULL DEFAULT 1"),
            ):
                if name not in column_columns:
                    conn.execute(f"ALTER TABLE data_columns ADD COLUMN {name} {definition}")
            policy_columns = {r[1] for r in conn.execute("PRAGMA table_info(data_health_policy)")}
            if "notification_format" not in policy_columns:
                conn.execute(
                    "ALTER TABLE data_health_policy ADD COLUMN notification_format TEXT NOT NULL DEFAULT 'generic'"
                )

    def create_connection(self, payload: dict[str, Any]) -> dict[str, Any]:
        connector = str(payload["connector"])
        if connector not in {"sqlite", "postgres", "mysql", "doris"}:
            raise SemanticCatalogError(
                "UNSUPPORTED_CONNECTOR", "当前支持 SQLite、PostgreSQL、MySQL 和 Doris"
            )
        secret_ref = str(payload.get("secret_ref") or "").strip()
        if connector in {"postgres", "mysql", "doris"} and not secret_ref:
            raise SemanticCatalogError(
                "INVALID_CONNECTION", f"{connector} 必须提供服务端密钥引用"
            )
        if payload.get("schema_name") and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", str(payload["schema_name"])):
            raise SemanticCatalogError("INVALID_CONNECTION", "Schema 名称不合法")
        connection_id = f"conn-{uuid.uuid4().hex[:12]}"
        config = dict(payload.get("config") or {})
        if payload.get("sslmode") and connector == "postgres":
            config["sslmode"] = str(payload["sslmode"])
        now = _now()
        with state_connection(self.db_path, write=True) as conn:
            if conn.execute("SELECT 1 FROM data_connections WHERE name=?", (str(payload["name"]),)).fetchone():
                raise SemanticCatalogError("CONNECTION_EXISTS", "连接名称已存在")
            conn.execute(
                """
                INSERT INTO data_connections(connection_id,name,connector,database_name,
                    schema_name,secret_ref,config_json,readonly,enabled,status,revision,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,1,1,'untested',0,?,?)
                """,
                (connection_id, str(payload["name"]), connector, str(payload["database_name"]),
                 payload.get("schema_name"), secret_ref or None,
                 json.dumps(config, ensure_ascii=False, sort_keys=True), now, now),
            )
        return self.view_connection(connection_id)

    def view_connection(self, connection_id: str) -> dict[str, Any]:
        with state_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM data_connections WHERE connection_id=?", (connection_id,)).fetchone()
        if row is None:
            raise SemanticCatalogError("CONNECTION_NOT_FOUND", "数据连接不存在")
        return {
            "connection_id": row["connection_id"], "name": row["name"], "connector": row["connector"],
            "database_name": row["database_name"], "schema_name": row["schema_name"],
            "readonly": bool(row["readonly"]), "enabled": bool(row["enabled"]), "status": row["status"],
            "last_tested_at": row["last_tested_at"], "last_error": row["last_error"],
            "engine_version": row["engine_version"],
            "watermark": _watermark_from_config(row["config_json"]),
            "sslmode": _sslmode_from_config(row["config_json"]),
            "secret_configured": bool(row["secret_ref"]), "revision": int(row["revision"]),
        }

    def seed_builtin(
        self,
        *,
        database_path: Path | str,
        dataset_id: str,
    ) -> bool:
        db = Path(database_path)
        if not db.is_file():
            raise SemanticCatalogError("DATABASE_UNAVAILABLE", "内置数据文件不存在")
        now = _now()
        with state_connection(self.db_path, write=True) as conn:
            existing = conn.execute(
                "SELECT database_name FROM data_connections WHERE connection_id=?",
                (BUILTIN_CONNECTION_ID,),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO data_connections(
                    connection_id,name,connector,database_name,readonly,status,
                    last_tested_at,last_error,revision,created_at,updated_at
                ) VALUES (?,?,?,?,1,'connected',?,NULL,1,?,?)
                ON CONFLICT(connection_id) DO UPDATE SET
                    database_name=excluded.database_name,
                    updated_at=excluded.updated_at
                """,
                (BUILTIN_CONNECTION_ID, "本地演示数据", "sqlite", dataset_id, now, now, now),
            )
        if existing is None or existing["database_name"] != dataset_id:
            self.discover(BUILTIN_CONNECTION_ID, database_path=db)
        with state_connection(self.db_path) as conn:
            existing = conn.execute(
                "SELECT 1 FROM semantic_models WHERE model_id=?", (BUILTIN_MODEL_ID,)
            ).fetchone()
        self._seed_semantic_model()

    def test_connection(
        self,
        connection_id: str,
        *,
        database_path: Path | str,
    ) -> dict[str, Any]:
        ok = False
        error = ""
        version = ""
        try:
            result = self._connector(connection_id, database_path=database_path).test()
            ok = bool(result.get("ok"))
            version = str(result.get("version") or "")
        except Exception as exc:
            # Bad credentials/unreachable hosts surface as driver-specific
            # exceptions (psycopg, sqlite3, socket). This boundary owns the
            # friendly connection-health response; never leak the DSN itself.
            error = str(exc)[:500]
        now = _now()
        with state_connection(self.db_path, write=True) as conn:
            conn.execute(
                """
                UPDATE data_connections
                SET status=?,last_tested_at=?,last_error=?,engine_version=?,
                    revision=revision+1,updated_at=?
                WHERE connection_id=?
                """,
                ("connected" if ok else "error", now, error or None, version or None, now, connection_id),
            )
        return {"ok": ok, "status": "connected" if ok else "error", "error": error, "version": version}

    def discover(
        self,
        connection_id: str,
        *,
        database_path: Path | str,
    ) -> dict[str, Any]:
        now = _now()
        try:
            discovered = self._connector(connection_id, database_path=database_path).discover()
        except Exception as exc:
            raise SemanticCatalogError(
                "DISCOVERY_FAILED", f"同步数据结构失败: {str(exc)[:500]}"
            ) from exc
        metadata = _demo_metadata()
        for item in discovered:
            _enrich_discovered(item, metadata)
            item["schema_hash"] = asset_fingerprint(item)

        with state_connection(self.db_path, write=True) as conn:
            conn.execute("UPDATE data_columns SET schema_hash='missing' WHERE asset_id IN (SELECT asset_id FROM data_assets WHERE connection_id=?)", (connection_id,))
            conn.execute("UPDATE data_assets SET schema_hash='missing' WHERE connection_id=?", (connection_id,))
            for item in discovered:
                asset_id = f"{connection_id}:{item['name']}"
                exposed = item["name"] in {"dm_cash", "dm_cash_daily", "dm_inventory"}
                conn.execute(
                    """
                    INSERT INTO data_assets(
                        asset_id,connection_id,name,object_type,display_name,description,
                        physical_comment,grain,exposed,row_estimate,schema_hash,synced_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(connection_id,name) DO UPDATE SET
                        object_type=excluded.object_type,
                        display_name=CASE
                            WHEN data_assets.display_name='' THEN excluded.display_name
                            ELSE data_assets.display_name END,
                        description=CASE
                            WHEN data_assets.description='' THEN excluded.description
                            ELSE data_assets.description END,
                        physical_comment=excluded.physical_comment,
                        grain=CASE
                            WHEN data_assets.grain='' THEN excluded.grain
                            ELSE data_assets.grain END,
                        schema_hash=excluded.schema_hash,
                        synced_at=excluded.synced_at
                    """,
                    (
                        asset_id,
                        connection_id,
                        item["name"],
                        item["type"],
                        item.get("display_name", ""),
                        item.get("description", ""),
                        item.get("physical_comment", ""),
                        item.get("grain", ""),
                        int(exposed),
                        None,
                        item["schema_hash"],
                        now,
                    ),
                )
                for column in item["columns"]:
                    conn.execute(
                        """
                        INSERT INTO data_columns(
                            asset_id,column_name,ordinal,data_type,nullable,
                            display_name,description,physical_comment,semantic_role,unit,
                            exposed,schema_hash
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(asset_id,column_name) DO UPDATE SET
                            ordinal=excluded.ordinal,
                            data_type=excluded.data_type,
                            nullable=excluded.nullable,
                            display_name=CASE
                                WHEN data_columns.display_name='' THEN excluded.display_name
                                ELSE data_columns.display_name END,
                            description=CASE
                                WHEN data_columns.description='' THEN excluded.description
                                ELSE data_columns.description END,
                            physical_comment=excluded.physical_comment,
                            semantic_role=CASE
                                WHEN data_columns.semantic_role='' THEN excluded.semantic_role
                                ELSE data_columns.semantic_role END,
                            unit=CASE
                                WHEN data_columns.unit='' THEN excluded.unit
                                ELSE data_columns.unit END,
                            schema_hash=excluded.schema_hash
                        """,
                        (
                            asset_id,
                            column["name"],
                            column["ordinal"],
                            column["data_type"],
                            int(column["nullable"]),
                            column.get("display_name", ""),
                            column.get("description", ""),
                            column.get("physical_comment", ""),
                            column.get("semantic_role", ""),
                            column.get("unit", ""),
                            1,
                            item["schema_hash"],
                        ),
                    )
            conn.execute("DELETE FROM data_columns WHERE schema_hash='missing' AND asset_id IN (SELECT asset_id FROM data_assets WHERE connection_id=?)", (connection_id,))
            conn.execute(
                """
                UPDATE data_connections
                SET status='connected',last_tested_at=?,last_error=NULL,
                    revision=revision+1,updated_at=?
                WHERE connection_id=?
                """,
                (now, now, connection_id),
            )
        return {
            "objects": len(discovered),
            "columns": sum(len(item["columns"]) for item in discovered),
            "synced_at": now,
        }

    def set_watermark(
        self,
        connection_id: str,
        *,
        model_id: str = BUILTIN_MODEL_ID,
        view: str | None,
        column: str | None,
        expected_revision: int,
    ) -> dict[str, Any]:
        view = str(view or "").strip()
        column = str(column or "").strip()
        if bool(view) != bool(column):
            raise SemanticCatalogError(
                "INVALID_WATERMARK", "水位视图和字段必须同时设置或同时清空"
            )
        if view and view not in {"dm_cash", "dm_cash_daily", "dm_inventory"}:
            raise SemanticCatalogError(
                "INVALID_WATERMARK", "水位只能使用受控 DM 视图"
            )
        if view and not _IDENT.fullmatch(column):
            raise SemanticCatalogError("INVALID_WATERMARK", "水位字段名不合法")
        with state_connection(self.db_path, write=True) as conn:
            connection = conn.execute(
                "SELECT * FROM data_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
            if connection is None:
                raise SemanticCatalogError("CONNECTION_NOT_FOUND", "数据连接不存在")
            if int(connection["revision"]) != expected_revision:
                raise SemanticCatalogError(
                    "REVISION_MISMATCH", "数据连接已变化，请刷新后重试"
                )
            if view:
                asset = conn.execute(
                    """
                    SELECT asset_id FROM data_assets
                    WHERE connection_id=? AND name=? AND schema_hash!='missing'
                    """,
                    (connection_id, view),
                ).fetchone()
                if asset is None:
                    raise SemanticCatalogError(
                        "VIEW_NOT_FOUND", "水位视图尚未同步或不可见"
                    )
                field = conn.execute(
                    """
                    SELECT data_type FROM data_columns
                    WHERE asset_id=? AND column_name=? AND exposed=1
                    """,
                    (asset["asset_id"], column),
                ).fetchone()
                if field is None:
                    raise SemanticCatalogError(
                        "COLUMN_NOT_FOUND", "水位字段未开放或不存在"
                    )
                data_type = str(field["data_type"] or "").lower()
                if not (
                    any(token in data_type for token in ("date", "time"))
                    or column in {
                        "occurred_at",
                        "business_date",
                        "attributed_date",
                        "attributed_period",
                    }
                ):
                    raise SemanticCatalogError(
                        "INVALID_WATERMARK", "水位字段必须是日期或时间字段"
                    )
            config = json.loads(connection["config_json"] or "{}")
            if not isinstance(config, dict):
                config = {}
            if view:
                config["watermark"] = {"view": view, "column": column}
                freshness = config.get("freshness_by_model")
                if not isinstance(freshness, dict):
                    freshness = {}
                freshness[str(model_id)] = {"view": view, "column": column}
                config["freshness_by_model"] = freshness
            else:
                config.pop("watermark", None)
                freshness = config.get("freshness_by_model")
                if isinstance(freshness, dict):
                    freshness.pop(str(model_id), None)
                    if freshness:
                        config["freshness_by_model"] = freshness
                    else:
                        config.pop("freshness_by_model", None)
            now = _now()
            conn.execute(
                """
                UPDATE data_connections
                SET config_json=?,revision=revision+1,updated_at=?
                WHERE connection_id=?
                """,
                (json.dumps(config, ensure_ascii=False, sort_keys=True), now, connection_id),
            )
            revision = int(connection["revision"]) + 1
        return {
            "connection_id": connection_id,
            "model_id": str(model_id),
            "watermark": {"view": view, "column": column} if view else None,
            "revision": revision,
        }

    def connection_impact(self, connection_id: str) -> dict[str, Any]:
        with state_connection(self.db_path) as conn:
            connection = conn.execute(
                "SELECT * FROM data_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
            if connection is None:
                raise SemanticCatalogError("CONNECTION_NOT_FOUND", "数据连接不存在")
            models = conn.execute(
                "SELECT model_id,name FROM semantic_models WHERE connection_id=?",
                (connection_id,),
            ).fetchall()
            release_rows = conn.execute(
                """
                SELECT release_id,model_revision,state,runtime_active,snapshot_json
                FROM semantic_releases
                ORDER BY published_at
                """
            ).fetchall()
        releases = []
        for row in release_rows:
            try:
                snapshot = json.loads(row["snapshot_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if snapshot.get("connection_id") == connection_id:
                releases.append({
                    "release_id": row["release_id"],
                    "model_revision": int(row["model_revision"]),
                    "state": row["state"],
                    "runtime_active": bool(row["runtime_active"]),
                })
        release_ids = [item["release_id"] for item in releases]
        session_ids: set[str] = set()
        if release_ids:
            placeholders = ",".join("?" for _ in release_ids)
            try:
                with state_connection(self.db_path) as conn:
                    rows = conn.execute(
                        f"""
                        SELECT DISTINCT thread_id FROM query_results
                        WHERE json_extract(dependencies_json, '$.semantic_release_id')
                              IN ({placeholders})
                        """,
                        release_ids,
                    ).fetchall()
                session_ids = {str(row["thread_id"]) for row in rows}
            except sqlite3.Error:
                with state_connection(self.db_path) as conn:
                    rows = conn.execute("SELECT thread_id,dependencies_json FROM query_results").fetchall()
                for row in rows:
                    try:
                        dependencies = json.loads(row["dependencies_json"] or "{}")
                    except (TypeError, ValueError):
                        continue
                    if dependencies.get("semantic_release_id") in release_ids:
                        session_ids.add(str(row["thread_id"]))
        is_builtin = connection_id == BUILTIN_CONNECTION_ID
        can_disable = not models
        can_delete = not is_builtin and not models and not releases
        return {
            "connection_id": connection_id,
            "name": connection["name"],
            "enabled": bool(connection["enabled"]),
            "revision": int(connection["revision"]),
            "models": [
                {"model_id": row["model_id"], "name": row["name"]} for row in models
            ],
            "releases": releases,
            "impacted_sessions": len(session_ids),
            "can_disable": can_disable,
            "can_delete": can_delete,
            "protected": is_builtin,
            "summary": (
                "内置演示连接受保护，不可删除"
                if is_builtin
                else "仍有语义模型或历史发布引用，只能停用/保留"
                if not can_disable or releases
                else "未被模型或发布引用，可以安全停用或删除"
            ),
        }

    def health_overview(self) -> dict[str, Any]:
        with state_connection(self.db_path) as conn:
            connections = conn.execute(
                "SELECT * FROM data_connections ORDER BY created_at"
            ).fetchall()
            check_rows = conn.execute(
                "SELECT * FROM data_source_checks ORDER BY checked_at DESC"
            ).fetchall()
            issue_rows = conn.execute(
                """
                SELECT * FROM data_health_issues
                WHERE model_id=? AND status!='resolved'
                ORDER BY last_seen_at DESC
                """,
                (BUILTIN_MODEL_ID,),
            ).fetchall()
            event_rows = conn.execute(
                """
                SELECT * FROM data_health_issue_events
                ORDER BY created_at DESC
                """
            ).fetchall()
            policy_row = conn.execute(
                "SELECT * FROM data_health_policy WHERE model_id=?",
                (BUILTIN_MODEL_ID,),
            ).fetchone()
            notification_rows = conn.execute(
                "SELECT status,COUNT(*) AS count FROM data_health_notifications GROUP BY status"
            ).fetchall()
            recent_notifications = conn.execute(
                """
                SELECT notification_id,issue_id,event,status,attempts,last_error,
                       created_at,sent_at
                FROM data_health_notifications
                ORDER BY created_at DESC LIMIT 5
                """
            ).fetchall()
            model_count = conn.execute("SELECT COUNT(*) AS count FROM semantic_models").fetchone()["count"]
            asset_count = conn.execute(
                "SELECT COUNT(*) AS count FROM data_assets WHERE schema_hash!='missing'"
            ).fetchone()["count"]
            scope_rule_count = conn.execute(
                "SELECT COUNT(*) AS count FROM data_scope_rules WHERE enabled=1"
            ).fetchone()["count"]
        latest_checks: dict[str, dict[str, Any]] = {}
        policy = {
            "overdue_hours": int(policy_row["overdue_hours"]) if policy_row else 24,
            "escalation_hours": int(policy_row["escalation_hours"]) if policy_row else 48,
            "notification_channel": policy_row["notification_channel"] if policy_row else "in_app",
            "notification_format": policy_row["notification_format"] if policy_row else "generic",
            "webhook_configured": bool((os.environ.get("AIYYKF_HEALTH_WEBHOOK_URL") or "").strip()),
            "email_configured": bool(
                (os.environ.get("AIYYKF_HEALTH_EMAIL_TO") or "").strip()
                and (os.environ.get("AIYYKF_SMTP_HOST") or "").strip()
            ),
        }
        notification_counts = {str(row["status"]): int(row["count"]) for row in notification_rows}
        notifications = {
            "pending": notification_counts.get("pending", 0),
            "sent": notification_counts.get("sent", 0),
            "failed": notification_counts.get("failed", 0),
            "skipped": notification_counts.get("skipped", 0),
            "recent": [
                {
                    "notification_id": row["notification_id"],
                    "issue_id": row["issue_id"],
                    "event": row["event"],
                    "status": row["status"],
                    "attempts": int(row["attempts"]),
                    "last_error": row["last_error"],
                    "created_at": row["created_at"],
                    "sent_at": row["sent_at"],
                }
                for row in recent_notifications
            ],
        }
        for row in check_rows:
            latest_checks.setdefault(
                str(row["connection_id"]),
                json.loads(row["result_json"] or "{}"),
            )
        persisted_issues = {
            (str(row["connection_id"]), str(row["kind"])): row for row in issue_rows
        }
        issue_events: dict[str, list[dict[str, Any]]] = {}
        for row in event_rows:
            events = issue_events.setdefault(str(row["issue_id"]), [])
            if len(events) < 5:
                events.append({
                    "action": row["action"],
                    "actor": row["actor"],
                    "note": row["note"],
                    "created_at": row["created_at"],
                })
        issues: list[dict[str, Any]] = []
        items: list[dict[str, Any]] = []
        for row in connections:
            connection_id = str(row["connection_id"])
            latest = latest_checks.get(connection_id)
            if row["status"] == "error":
                issues.append({
                    "connection_id": connection_id,
                    "name": row["name"],
                    "kind": "connection_error",
                    "message": row["last_error"] or "连接测试失败",
                })
            elif row["status"] == "untested":
                issues.append({
                    "connection_id": connection_id,
                    "name": row["name"],
                    "kind": "connection_untested",
                    "message": "尚未完成连接测试",
                })
            if latest and not latest.get("ok", False):
                persisted = persisted_issues.get((connection_id, "source_drift"))
                issue = {
                    "connection_id": connection_id,
                    "name": row["name"],
                    "kind": "source_drift",
                    "message": latest.get("message") or "来源结构检查未通过",
                    "changed": latest.get("changed") or [],
                }
                if persisted is not None:
                    try:
                        opened_at = datetime.fromisoformat(str(persisted["opened_at"]).replace("Z", "+00:00"))
                        if opened_at.tzinfo is None:
                            opened_at = opened_at.replace(tzinfo=timezone.utc)
                        age_seconds = max(
                            0,
                            int((datetime.now(timezone.utc) - opened_at).total_seconds()),
                        )
                    except (TypeError, ValueError):
                        age_seconds = 0
                    issue.update({
                        "issue_id": persisted["issue_id"],
                        "status": persisted["status"],
                        "assignee": persisted["assignee"],
                        "note": persisted["note"],
                        "opened_at": persisted["opened_at"],
                        "last_seen_at": persisted["last_seen_at"],
                        "age_seconds": age_seconds,
                        "overdue": persisted["status"] != "resolved" and age_seconds > policy["overdue_hours"] * 3600,
                        "escalated": persisted["status"] != "resolved" and age_seconds > policy["escalation_hours"] * 3600,
                        "priority": "high",
                        "events": issue_events.get(str(persisted["issue_id"]), []),
                    })
                issues.append(issue)
            items.append({
                "connection_id": connection_id,
                "name": row["name"],
                "connector": row["connector"],
                "enabled": bool(row["enabled"]),
                "status": row["status"],
                "engine_version": row["engine_version"],
                "last_tested_at": row["last_tested_at"],
                "last_check": latest,
            })
        return {
            "generated_at": _now(),
            "scheduler_interval_seconds": int(getattr(self, "health_interval_seconds", 0) or 0),
            "policy": policy,
            "summary": {
                "connections": len(items),
                "enabled_connections": sum(1 for item in items if item["enabled"]),
                "models": int(model_count),
                "assets": int(asset_count),
                "scope_rules": int(scope_rule_count),
                "issues": len(issues),
            },
            "connections": items,
            "issues": issues,
            "notifications": notifications,
        }

    def update_health_issue(
        self,
        issue_id: str,
        *,
        status: str,
        assignee: str | None = None,
        note: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        if status not in {"open", "acknowledged", "resolved"}:
            raise SemanticCatalogError("INVALID_ISSUE_STATUS", "问题状态不支持")
        with state_connection(self.db_path, write=True) as conn:
            row = conn.execute(
                "SELECT * FROM data_health_issues WHERE issue_id=?", (issue_id,)
            ).fetchone()
            if row is None:
                raise SemanticCatalogError("ISSUE_NOT_FOUND", "健康问题不存在")
            conn.execute(
                """
                UPDATE data_health_issues
                SET status=?,assignee=?,note=?,updated_at=?
                WHERE issue_id=?
                """,
                (status, assignee, note, _now(), issue_id),
            )
            action = {
                "open": "reopened",
                "acknowledged": "acknowledged",
                "resolved": "resolved",
            }[status]
            self._insert_health_issue_event(
                conn,
                issue_id,
                action,
                actor=actor,
                note=note,
                details=json.dumps({"assignee": assignee}, ensure_ascii=False),
            )
        return {"issue_id": issue_id, "status": status, "assignee": assignee, "note": note}

    def health_policy(self) -> dict[str, Any]:
        with state_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM data_health_policy WHERE model_id=?",
                (BUILTIN_MODEL_ID,),
            ).fetchone()
        return {
            "overdue_hours": int(row["overdue_hours"]) if row else 24,
            "escalation_hours": int(row["escalation_hours"]) if row else 48,
            "notification_channel": row["notification_channel"] if row else "in_app",
            "notification_format": row["notification_format"] if row else "generic",
        }

    def set_health_policy(
        self,
        *,
        overdue_hours: int,
        escalation_hours: int,
        notification_channel: str = "in_app",
        notification_format: str = "generic",
    ) -> dict[str, Any]:
        if not 1 <= overdue_hours <= 720 or not 1 <= escalation_hours <= 720:
            raise SemanticCatalogError("INVALID_HEALTH_POLICY", "健康阈值必须在 1..720 小时")
        if escalation_hours < overdue_hours:
            raise SemanticCatalogError("INVALID_HEALTH_POLICY", "升级阈值不能早于超时阈值")
        if notification_channel not in {"in_app", "webhook", "email"}:
            raise SemanticCatalogError("INVALID_HEALTH_POLICY", "通知渠道只支持应用内、Webhook 或邮件")
        if notification_format not in {"generic", "wecom", "dingtalk"}:
            raise SemanticCatalogError("INVALID_HEALTH_POLICY", "Webhook 格式只支持通用、企业微信或钉钉")
        with state_connection(self.db_path, write=True) as conn:
            conn.execute(
                """
                INSERT INTO data_health_policy(
                    model_id,overdue_hours,escalation_hours,notification_channel,
                    notification_format,updated_at
                ) VALUES (?,?,?,?,?,?)
                ON CONFLICT(model_id) DO UPDATE SET
                    overdue_hours=excluded.overdue_hours,
                    escalation_hours=excluded.escalation_hours,
                    notification_channel=excluded.notification_channel,
                    notification_format=excluded.notification_format,
                    updated_at=excluded.updated_at
                """,
                (
                    BUILTIN_MODEL_ID,
                    overdue_hours,
                    escalation_hours,
                    notification_channel,
                    notification_format,
                    _now(),
                ),
            )
        return {
            "overdue_hours": overdue_hours,
            "escalation_hours": escalation_hours,
            "notification_channel": notification_channel,
            "notification_format": notification_format,
        }

    def set_connection_enabled(
        self,
        connection_id: str,
        *,
        enabled: bool,
        expected_revision: int,
    ) -> dict[str, Any]:
        with state_connection(self.db_path, write=True) as conn:
            row = conn.execute(
                "SELECT * FROM data_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
            if row is None:
                raise SemanticCatalogError("CONNECTION_NOT_FOUND", "数据连接不存在")
            if int(row["revision"]) != expected_revision:
                raise SemanticCatalogError("REVISION_MISMATCH", "数据连接已变化，请刷新后重试")
            if not enabled and conn.execute(
                "SELECT 1 FROM semantic_models WHERE connection_id=? LIMIT 1",
                (connection_id,),
            ).fetchone():
                raise SemanticCatalogError(
                    "CONNECTION_IN_USE", "仍有语义模型使用该连接，请先切换模型连接"
                )
            now = _now()
            conn.execute(
                "UPDATE data_connections SET enabled=?,revision=revision+1,updated_at=? WHERE connection_id=?",
                (int(enabled), now, connection_id),
            )
        return {"connection_id": connection_id, "enabled": enabled, "revision": expected_revision + 1}

    def delete_connection(self, connection_id: str, *, expected_revision: int) -> None:
        if connection_id == BUILTIN_CONNECTION_ID:
            raise SemanticCatalogError(
                "BUILTIN_CONNECTION_PROTECTED", "内置演示连接不可删除"
            )
        with state_connection(self.db_path, write=True) as conn:
            row = conn.execute(
                "SELECT * FROM data_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
            if row is None:
                raise SemanticCatalogError("CONNECTION_NOT_FOUND", "数据连接不存在")
            if int(row["revision"]) != expected_revision:
                raise SemanticCatalogError("REVISION_MISMATCH", "数据连接已变化，请刷新后重试")
            if conn.execute(
                "SELECT 1 FROM semantic_models WHERE connection_id=? LIMIT 1",
                (connection_id,),
            ).fetchone():
                raise SemanticCatalogError("CONNECTION_IN_USE", "语义模型仍使用该连接")
            release_rows = conn.execute("SELECT snapshot_json FROM semantic_releases").fetchall()
            if any(
                json.loads(release["snapshot_json"] or "{}").get("connection_id") == connection_id
                for release in release_rows
            ):
                raise SemanticCatalogError(
                    "CONNECTION_IN_USE", "历史发布仍引用该连接，不能删除"
                )
            conn.execute(
                "DELETE FROM data_columns WHERE asset_id IN (SELECT asset_id FROM data_assets WHERE connection_id=?)",
                (connection_id,),
            )
            conn.execute("DELETE FROM data_assets WHERE connection_id=?", (connection_id,))
            conn.execute("DELETE FROM data_connections WHERE connection_id=?", (connection_id,))

    def check_source(self, *, database_path: Path | str) -> dict[str, Any]:
        """Compare live DM view structure with the last synced snapshot.

        This is a read-only admin preflight. It never accepts a drifted
        definition into the catalog; the administrator must explicitly sync
        the connection and publish a new semantic revision.
        """
        with state_connection(self.db_path) as conn:
            model = conn.execute(
                "SELECT * FROM semantic_models WHERE model_id=?", (BUILTIN_MODEL_ID,)
            ).fetchone()
            if model is None:
                raise SemanticCatalogError("MODEL_NOT_FOUND", "语义模型不存在")
            stored = conn.execute(
                """
                SELECT name, schema_hash, synced_at, object_type
                FROM data_assets
                WHERE connection_id=? AND name IN ('dm_cash', 'dm_inventory')
                ORDER BY name
                """,
                (model["connection_id"],),
            ).fetchall()
            field_rows = conn.execute(
                "SELECT definition_json FROM semantic_fields WHERE model_id=? AND enabled=1",
                (BUILTIN_MODEL_ID,),
            ).fetchall()
            connection = conn.execute(
                "SELECT name, connector, engine_version FROM data_connections WHERE connection_id=?",
                (model["connection_id"],),
            ).fetchone()
        referenced: set[str] = set()
        for row in field_rows:
            try:
                definition = json.loads(row["definition_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if isinstance(definition, dict) and definition.get("source_view"):
                referenced.add(str(definition["source_view"]))
        if not referenced:
            referenced = {str(model["source_asset_id"]).split(":", 1)[-1]}
        stored = [row for row in stored if row["name"] in referenced]
        try:
            live_items = self._connector(
                str(model["connection_id"]), database_path=database_path
            ).discover()
        except Exception as exc:
            raise SemanticCatalogError(
                "SOURCE_CHECK_FAILED", f"来源检查失败: {str(exc)[:500]}"
            ) from exc
        live = {item["name"]: item for item in live_items}
        objects: list[dict[str, Any]] = []
        for row in stored:
            item = live.get(row["name"])
            if item is None:
                status, message = "missing", "来源对象不存在或当前账号不可见"
            elif not asset_fingerprint_matches(item, row["schema_hash"]):
                status, message = "changed", "来源定义或字段结构已变化"
            else:
                status, message = "ok", "结构一致"
            objects.append({
                "name": row["name"],
                "object_type": row["object_type"],
                "status": status,
                "message": message,
                "stored_synced_at": row["synced_at"],
            })
        result = {
            "ok": bool(objects) and all(item["status"] == "ok" for item in objects),
            "checked_at": _now(),
            "connection_id": str(model["connection_id"]),
            "connection_name": connection["name"] if connection else str(model["connection_id"]),
            "connector": connection["connector"] if connection else "unknown",
            "engine_version": connection["engine_version"] if connection else None,
            "objects": objects,
            "changed": [item["name"] for item in objects if item["status"] != "ok"],
            "message": (
                "未发现已同步 DM 视图，请先同步数据结构"
                if not objects
                else "来源结构一致"
                if all(item["status"] == "ok" for item in objects)
                else "发现来源结构变化，请同步结构后重新校验发布"
            ),
        }
        try:
            with state_connection(self.db_path, write=True) as conn:
                conn.execute(
                    """
                    INSERT INTO data_source_checks(
                        check_id,model_id,connection_id,checked_at,ok,result_json
                    ) VALUES (?,?,?,?,?,?)
                    """,
                    (
                        f"check-{uuid.uuid4().hex[:12]}",
                        BUILTIN_MODEL_ID,
                        result["connection_id"],
                        result["checked_at"],
                        int(result["ok"]),
                        json.dumps(result, ensure_ascii=False, sort_keys=True),
                    ),
                )
        except sqlite3.Error:
            pass
        self._sync_source_health_issue(
            str(model["model_id"]),
            str(result["connection_id"]),
            result,
        )
        self.dispatch_health_notifications()
        return result

    def _sync_source_health_issue(
        self, model_id: str, connection_id: str, result: dict[str, Any]
    ) -> None:
        now = _now()
        details = json.dumps(
            {"message": result.get("message"), "changed": result.get("changed") or []},
            ensure_ascii=False,
            sort_keys=True,
        )
        with state_connection(self.db_path, write=True) as conn:
            row = conn.execute(
                """
                SELECT * FROM data_health_issues
                WHERE model_id=? AND connection_id=? AND kind='source_drift'
                """,
                (model_id, connection_id),
            ).fetchone()
            if result.get("ok"):
                if row is not None and row["status"] != "resolved":
                    conn.execute(
                        """
                        UPDATE data_health_issues
                        SET status='resolved',updated_at=?,last_seen_at=?,details_json=?
                        WHERE issue_id=?
                        """,
                        (now, now, details, row["issue_id"]),
                    )
                    self._insert_health_issue_event(
                        conn, row["issue_id"], "resolved", actor="system", note="来源检查恢复", details=details
                    )
                    self._enqueue_health_notification(
                        conn, row["issue_id"], "resolved", note="来源检查恢复", details=details
                    )
                return
            if row is None:
                issue_id = f"issue-{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO data_health_issues(
                        issue_id,model_id,connection_id,kind,status,assignee,note,
                        opened_at,updated_at,last_seen_at,details_json
                    ) VALUES (?,?,?,'source_drift','open',NULL,NULL,?,?,?,?)
                    """,
                    (
                        issue_id,
                        model_id,
                        connection_id,
                        now,
                        now,
                        now,
                        details,
                    ),
                )
                self._insert_health_issue_event(
                    conn, issue_id, "opened", actor="system", note="来源检查发现漂移", details=details
                )
                self._enqueue_health_notification(
                    conn, issue_id, "opened", note="来源检查发现漂移", details=details
                )
                return
            status = "open" if row["status"] == "resolved" else row["status"]
            conn.execute(
                """
                UPDATE data_health_issues
                SET status=?,assignee=CASE WHEN status='resolved' THEN NULL ELSE assignee END,
                    note=CASE WHEN status='resolved' THEN NULL ELSE note END,
                    updated_at=?,last_seen_at=?,details_json=?
                WHERE issue_id=?
                """,
                (status, now, now, details, row["issue_id"]),
            )
            if row["status"] == "resolved":
                self._insert_health_issue_event(
                    conn, row["issue_id"], "reopened", actor="system", note="来源漂移再次出现", details=details
                )
                self._enqueue_health_notification(
                    conn, row["issue_id"], "reopened", note="来源漂移再次出现", details=details
                )

    @staticmethod
    def _insert_health_issue_event(
        conn,
        issue_id: str,
        action: str,
        *,
        actor: str | None,
        note: str | None,
        details: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO data_health_issue_events(
                event_id,issue_id,action,actor,note,created_at,details_json
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (
                f"event-{uuid.uuid4().hex[:12]}",
                issue_id,
                action,
                actor,
                note,
                _now(),
                details,
            ),
        )

    @staticmethod
    def _enqueue_health_notification(
        conn,
        issue_id: str,
        event: str,
        *,
        note: str | None,
        details: str,
    ) -> None:
        policy = conn.execute(
            "SELECT notification_channel FROM data_health_policy WHERE model_id=?",
            (BUILTIN_MODEL_ID,),
        ).fetchone()
        channel = str(policy["notification_channel"]) if policy is not None else "in_app"
        if channel not in {"webhook", "email"}:
            return
        try:
            detail_payload = json.loads(details or "{}")
        except (TypeError, ValueError):
            detail_payload = {}
        payload = {
            "event": event,
            "issue_id": issue_id,
            "note": note,
            "details": detail_payload,
        }
        now = _now()
        conn.execute(
            """
            INSERT INTO data_health_notifications(
                notification_id,issue_id,event,channel,payload_json,status,
                attempts,last_error,created_at,next_attempt_at,sent_at
            ) VALUES (?,?,?,?,?,'pending',0,NULL,?, ?,NULL)
            """,
            (
                f"notify-{uuid.uuid4().hex[:12]}",
                issue_id,
                event,
                channel,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )

    def dispatch_health_notifications(self, *, limit: int = 20) -> dict[str, int]:
        """Send pending webhook outbox rows without leaking URL or response bodies."""
        import os
        import urllib.error
        import urllib.request
        from datetime import timedelta

        url = (os.environ.get("AIYYKF_HEALTH_WEBHOOK_URL") or "").strip()
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        sent = failed = skipped = 0
        with state_connection(self.db_path, write=True) as conn:
            rows = conn.execute(
                """
                SELECT * FROM data_health_notifications
                WHERE status IN ('pending','failed') AND next_attempt_at<=?
                ORDER BY created_at LIMIT ?
                """,
                (now, int(limit)),
            ).fetchall()
            policy_row = conn.execute(
                "SELECT notification_format FROM data_health_policy WHERE model_id=?",
                (BUILTIN_MODEL_ID,),
            ).fetchone()
            notification_format = (
                str(policy_row["notification_format"]) if policy_row is not None else "generic"
            )
            for row in rows:
                attempts = int(row["attempts"]) + 1
                error = ""
                payload_json = str(row["payload_json"])
                channel = str(row["channel"] or "webhook")
                if channel == "email":
                    error = self._send_email_health(payload_json)
                else:
                    if not url:
                        conn.execute(
                            """
                            UPDATE data_health_notifications
                            SET status='skipped',attempts=attempts+1,
                                last_error='WEBHOOK_NOT_CONFIGURED'
                            WHERE notification_id=?
                            """,
                            (row["notification_id"],),
                        )
                        skipped += 1
                        continue
                    if notification_format in {"wecom", "dingtalk"}:
                        try:
                            generic_payload = json.loads(payload_json)
                        except (TypeError, ValueError):
                            generic_payload = {}
                        details = generic_payload.get("details") or {}
                        message = str(
                            details.get("message")
                            or generic_payload.get("note")
                            or generic_payload.get("event")
                            or "来源健康事件"
                        )
                        payload_json = json.dumps(
                            {
                                "msgtype": "text",
                                "text": {
                                    "content": f"[AIYYKF] {generic_payload.get('event', 'health')}：{message}（{row['issue_id']}）"
                                },
                            },
                            ensure_ascii=False,
                        )
                    try:
                        request = urllib.request.Request(
                            url,
                            data=payload_json.encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urllib.request.urlopen(request, timeout=5) as response:
                            if not 200 <= int(response.status) < 300:
                                error = f"HTTP_{int(response.status)}"
                    except urllib.error.HTTPError as exc:
                        error = f"HTTP_{int(exc.code)}"
                    except Exception as exc:  # noqa: BLE001 — safe class-only diagnostic
                        error = type(exc).__name__
                if error == "EMAIL_NOT_CONFIGURED":
                    conn.execute(
                        """
                        UPDATE data_health_notifications
                        SET status='skipped',attempts=?,last_error=?
                        WHERE notification_id=?
                        """,
                        (attempts, error, row["notification_id"]),
                    )
                    skipped += 1
                    continue
                if not error:
                    conn.execute(
                        """
                        UPDATE data_health_notifications
                        SET status='sent',attempts=?,last_error=NULL,
                            next_attempt_at=?,sent_at=?
                        WHERE notification_id=?
                        """,
                        (attempts, now, now, row["notification_id"]),
                    )
                    sent += 1
                    continue
                status = "skipped" if attempts >= 5 else "failed"
                delay = min(300, 30 * (2 ** min(max(attempts - 1, 0), 4)))
                next_attempt = (now_dt + timedelta(seconds=delay)).isoformat()
                conn.execute(
                    """
                    UPDATE data_health_notifications
                    SET status=?,attempts=?,last_error=?,next_attempt_at=?
                    WHERE notification_id=?
                    """,
                    (status, attempts, error, next_attempt, row["notification_id"]),
                )
                if status == "failed":
                    failed += 1
                else:
                    skipped += 1
            pending = conn.execute(
                "SELECT COUNT(*) AS count FROM data_health_notifications WHERE status='pending'"
            ).fetchone()["count"]
        return {
            "selected": len(rows),
            "sent": sent,
            "failed": failed,
            "skipped": skipped,
            "pending": int(pending or 0),
        }

    @staticmethod
    def _send_email_health(payload_json: str) -> str:
        """Send one health event via SMTP; return a safe error code, empty on success."""
        import os
        import smtplib
        from email.message import EmailMessage

        recipients = [
            item.strip()
            for item in (os.environ.get("AIYYKF_HEALTH_EMAIL_TO") or "").split(",")
            if item.strip()
        ]
        host = (os.environ.get("AIYYKF_SMTP_HOST") or "").strip()
        if not recipients or not host:
            return "EMAIL_NOT_CONFIGURED"
        try:
            port = int(os.environ.get("AIYYKF_SMTP_PORT") or "587")
        except ValueError:
            port = 587
        security = (os.environ.get("AIYYKF_SMTP_SECURITY") or "starttls").strip().lower()
        user = os.environ.get("AIYYKF_SMTP_USER") or ""
        password = os.environ.get("AIYYKF_SMTP_PASSWORD") or ""
        sender = os.environ.get("AIYYKF_HEALTH_EMAIL_FROM") or user or "aiyykf@localhost"
        try:
            body = json.loads(payload_json)
        except (TypeError, ValueError):
            body = {"event": "health", "issue_id": "unknown"}
        details = body.get("details") or {}
        message = EmailMessage()
        message["Subject"] = f"[AIYYKF] health {body.get('event', 'event')}"
        message["From"] = sender
        message["To"] = ", ".join(recipients)
        message.set_content(
            "\n".join(
                [
                    f"event: {body.get('event', '')}",
                    f"issue_id: {body.get('issue_id', '')}",
                    f"message: {details.get('message', body.get('note', ''))}",
                    f"changed: {', '.join(details.get('changed') or [])}",
                ]
            )
        )
        try:
            if security == "ssl":
                client = smtplib.SMTP_SSL(host, port, timeout=5)
            else:
                client = smtplib.SMTP(host, port, timeout=5)
            with client:
                if security == "starttls":
                    client.starttls()
                if user:
                    client.login(user, password)
                client.send_message(message)
            return ""
        except Exception as exc:  # noqa: BLE001 — safe class-only diagnostic
            return type(exc).__name__

    def _connector(self, connection_id: str, *, database_path: Path | str):
        with state_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM data_connections WHERE connection_id=?", (connection_id,)
            ).fetchone()
        if row is None:
            raise SemanticCatalogError("CONNECTION_NOT_FOUND", "数据连接不存在")
        if "enabled" in row.keys() and not row["enabled"]:
            raise SemanticCatalogError("CONNECTION_DISABLED", "数据连接已停用")
        if row["connector"] == "sqlite":
            config = json.loads(row["config_json"] or "{}")
            path = database_path if connection_id == BUILTIN_CONNECTION_ID else config.get("path")
            if not path:
                raise SemanticCatalogError("INVALID_CONNECTION", "SQLite 连接缺少服务端文件路径")
            return SQLiteConnector(path)
        if row["connector"] == "postgres":
            if not row["secret_ref"]:
                raise SemanticCatalogError("INVALID_CONNECTION", "PostgreSQL 连接缺少密钥引用")
            return PostgresConnector(
                secret_ref=row["secret_ref"],
                schema_name=row["schema_name"] or "public",
                sslmode=_sslmode_from_config(row["config_json"]),
            )
        if row["connector"] in {"mysql", "doris"}:
            if not row["secret_ref"]:
                raise SemanticCatalogError(
                    "INVALID_CONNECTION", f"{row['connector']} 连接缺少密钥引用"
                )
            connector_cls = MySQLConnector if row["connector"] == "mysql" else DorisConnector
            return connector_cls(
                secret_ref=row["secret_ref"],
                schema_name=row["schema_name"] or row["database_name"],
            )
        raise SemanticCatalogError("UNSUPPORTED_CONNECTOR", "数据连接类型不受支持")

    def connector_for_snapshot(self, snapshot: dict[str, Any] | None, *, database_path: Path | str):
        connection_id = str((snapshot or {}).get("connection_id") or BUILTIN_CONNECTION_ID)
        connector = self._connector(connection_id, database_path=database_path)
        connector.expected_asset_fingerprints = dict(
            (snapshot or {}).get("asset_fingerprints") or {}
        )
        with state_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT config_json FROM data_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
        connector.watermark_config = _watermark_from_config(
            row["config_json"] if row is not None else None
        )
        return connector

    def _seed_semantic_model(self) -> None:
        model_data = yaml.safe_load(semantic_model_path().read_text(encoding="utf-8")) or {}
        model_id = str(model_data.get("id") or BUILTIN_MODEL_ID)
        catalog = load_catalog(catalog_path())
        now = _now()
        source_view = str((model_data.get("view_refs") or [""])[0])
        source_asset_id = f"{BUILTIN_CONNECTION_ID}:{source_view}"
        with state_connection(self.db_path, write=True) as conn:
            model_existed = conn.execute(
                "SELECT 1 FROM semantic_models WHERE model_id=?", (model_id,)
            ).fetchone() is not None
            conn.execute(
                """
                INSERT OR IGNORE INTO semantic_models(
                    model_id,connection_id,name,subject,source_asset_id,status,revision,created_at,updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    model_id,
                    BUILTIN_CONNECTION_ID,
                    "现金经营语义模型",
                    str(model_data.get("subject") or ""),
                    source_asset_id,
                    "draft",
                    int(model_data.get("revision") or 1),
                    now,
                    now,
                ),
            )
            inserted = False
            for name, raw in (model_data.get("dimensions") or {}).items():
                raw = dict(raw or {})
                inserted = self._insert_field(
                    conn,
                    model_id=model_id,
                    field_key=str(name),
                    kind="dimension",
                    display_name=str(raw.get("label") or name),
                    description=str(raw.get("description") or ""),
                    source_column=str(raw.get("column") or ""),
                    definition=raw,
                    now=now,
                ) or inserted
            terms = dict(model_data.get("terms") or {})
            aliases: dict[str, list[str]] = {}
            for term, metric_id in terms.items():
                aliases.setdefault(str(metric_id), []).append(str(term))
            for raw in model_data.get("metric_bindings") or []:
                raw = dict(raw)
                metric_id = str(raw.get("metric_id") or "")
                metric = catalog.metrics.get(metric_id)
                if metric is None:
                    continue
                aliases.setdefault(metric_id, []).extend(metric.aliases)
                inserted = self._insert_field(
                    conn,
                    model_id=model_id,
                    field_key=metric_id,
                    kind="metric",
                    display_name=metric.name,
                    description=metric.business_definition or metric.formula,
                    source_column=str(raw.get("source_column") or "") or None,
                    definition={**raw, "aliases": sorted(set(aliases.get(metric_id, ())))},
                    now=now,
                ) or inserted
            if inserted and model_existed:
                conn.execute(
                    "UPDATE semantic_models SET revision=revision+1,status='draft',updated_at=? WHERE model_id=?",
                    (now, model_id),
                )

    @staticmethod
    def _insert_field(
        conn: sqlite3.Connection,
        *,
        model_id: str,
        field_key: str,
        kind: str,
        display_name: str,
        description: str,
        source_column: str | None,
        definition: dict[str, Any],
        now: str,
    ) -> None:
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO semantic_fields(
                field_id,model_id,field_key,kind,display_name,description,
                source_column,enabled,definition_json,revision,updated_at
            ) VALUES (?,?,?,?,?,?,?,1,?,1,?)
            """,
            (
                f"{model_id}:{field_key}",
                model_id,
                field_key,
                kind,
                display_name,
                description,
                source_column,
                json.dumps(definition, ensure_ascii=False, sort_keys=True),
                now,
            ),
        )
        return cursor.rowcount > 0

    def view(self, *, database_path: Path | str, dataset_id: str) -> dict[str, Any]:
        self.seed_builtin(database_path=database_path, dataset_id=dataset_id)
        with state_connection(self.db_path) as conn:
            model = conn.execute(
                "SELECT * FROM semantic_models WHERE model_id=?", (BUILTIN_MODEL_ID,)
            ).fetchone()
            connection = conn.execute(
                "SELECT * FROM data_connections WHERE connection_id=?",
                (model["connection_id"] if model is not None else BUILTIN_CONNECTION_ID,),
            ).fetchone()
            connection_rows = conn.execute("SELECT * FROM data_connections ORDER BY created_at").fetchall()
            assets = conn.execute(
                """
                SELECT a.*, COUNT(c.column_name) AS column_count
                FROM data_assets a LEFT JOIN data_columns c ON c.asset_id=a.asset_id
                WHERE a.schema_hash != 'missing'
                GROUP BY a.asset_id
                ORDER BY CASE a.object_type WHEN 'view' THEN 0 ELSE 1 END,a.name
                """,
            ).fetchall()
            fields = conn.execute(
                """
                SELECT * FROM semantic_fields WHERE model_id=?
                ORDER BY CASE kind WHEN 'metric' THEN 0 ELSE 1 END,field_key
                """,
                (BUILTIN_MODEL_ID,),
            ).fetchall()
            scope_rule_rows = conn.execute(
                """
                SELECT scope_value,field_key,field_value,enabled
                FROM data_scope_rules WHERE model_id=?
                ORDER BY scope_value,field_key,field_value
                """,
                (BUILTIN_MODEL_ID,),
            ).fetchall()
            columns = conn.execute("SELECT * FROM data_columns ORDER BY asset_id,ordinal").fetchall()
            release = conn.execute(
                """
                SELECT * FROM semantic_releases
                WHERE model_id=? AND runtime_active=1
                ORDER BY published_at DESC LIMIT 1
                """,
                (BUILTIN_MODEL_ID,),
            ).fetchone()
            source_check_row = conn.execute(
                """
                SELECT result_json FROM data_source_checks
                WHERE model_id=? ORDER BY checked_at DESC LIMIT 1
                """,
                (BUILTIN_MODEL_ID,),
            ).fetchone()
        validation = self.validate(BUILTIN_MODEL_ID)
        watermark = _watermark_from_config(connection["config_json"])
        dataset_freshness = _dataset_freshness_from_config(
            connection["config_json"], BUILTIN_MODEL_ID
        )
        watermark_value = None
        if dataset_freshness:
            try:
                connector = self._connector(
                    connection["connection_id"], database_path=database_path
                )
                connector.watermark_config = dataset_freshness
                watermark_value = connector.watermark_value()
            except Exception:
                watermark_value = None
        scope_definition = next(
            (
                json.loads(row["definition_json"])
                for row in fields
                if row["kind"] == "dimension" and row["field_key"] == model["scope_field"]
            ),
            {},
        )
        scope_column = str(scope_definition.get("column") or "region_code")
        field_definitions = {
            row["field_key"]: json.loads(row["definition_json"] or "{}")
            for row in fields
            if row["kind"] == "dimension"
        }
        scope_rules = [
            {
                "scope_value": row["scope_value"],
                "field_key": row["field_key"],
                "field_value": row["field_value"],
                "enabled": bool(row["enabled"]),
                "column": str(field_definitions.get(row["field_key"], {}).get("column") or ""),
            }
            for row in scope_rule_rows
        ]
        try:
            source_check = json.loads(source_check_row["result_json"]) if source_check_row else None
        except (TypeError, ValueError):
            source_check = None
        return {
            "revision": int(model["revision"]),
            "connection": {
                "connection_id": connection["connection_id"],
                "name": connection["name"],
                "connector": connection["connector"],
                "database_name": connection["database_name"],
                "readonly": bool(connection["readonly"]),
                "enabled": bool(connection["enabled"]),
                "status": connection["status"],
                "last_tested_at": connection["last_tested_at"],
                "last_error": connection["last_error"],
                "engine_version": connection["engine_version"],
                "watermark": watermark,
                "watermark_value": watermark_value,
                "watermark_checked_at": _now() if watermark else None,
                "sslmode": _sslmode_from_config(connection["config_json"]),
                "revision": int(connection["revision"]),
            },
            "connections": [
                {
                    "connection_id": c["connection_id"], "name": c["name"], "connector": c["connector"],
                    "database_name": c["database_name"], "schema_name": c["schema_name"],
                    "readonly": bool(c["readonly"]), "enabled": bool(c["enabled"]), "status": c["status"],
                    "last_tested_at": c["last_tested_at"], "last_error": c["last_error"],
                    "engine_version": c["engine_version"],
                    "watermark": _watermark_from_config(c["config_json"]),
                    "watermark_value": (
                        watermark_value
                        if c["connection_id"] == connection["connection_id"]
                        else None
                    ),
                    "watermark_checked_at": (
                        _now()
                        if dataset_freshness and c["connection_id"] == connection["connection_id"]
                        else None
                    ),
                    "sslmode": _sslmode_from_config(c["config_json"]),
                    "secret_configured": bool(c["secret_ref"]), "revision": int(c["revision"]),
                }
                for c in connection_rows
            ],
            "assets": [
                {
                    "asset_id": row["asset_id"],
                    "connection_id": row["connection_id"],
                    "name": row["name"],
                    "object_type": row["object_type"],
                    "display_name": row["display_name"] or row["name"],
                    "display_name_annotated": _annotated(row["display_name"]),
                    "description": row["description"] or "",
                    "description_annotated": _annotated(row["description"]),
                    "physical_comment": row["physical_comment"] or "",
                    "physical_comment_annotated": _annotated(row["physical_comment"]),
                    "grain": row["grain"] or "",
                    "exposed": bool(row["exposed"]),
                    "eligible_for_agent": row["name"] in {"dm_cash", "dm_cash_daily", "dm_inventory"},
                    "column_count": int(row["column_count"]),
                    "schema_hash": row["schema_hash"],
                    "synced_at": row["synced_at"],
                    "columns": [{"name": c["column_name"], "data_type": c["data_type"],
                                 "display_name": c["display_name"] or c["column_name"],
                                 "display_name_annotated": _annotated(c["display_name"]),
                                 "description": c["description"] or "",
                                 "description_annotated": _annotated(c["description"]),
                                 "physical_comment": c["physical_comment"] or "",
                                 "physical_comment_annotated": _annotated(c["physical_comment"]),
                                 "semantic_role": c["semantic_role"] or "",
                                 "unit": c["unit"] or "",
                                 "exposed": bool(c["exposed"]), "pii_level": int(c["pii_level"] or 0),
                                 "pii_masking": bool(c["pii_masking"])}
                                for c in columns if c["asset_id"] == row["asset_id"]],
                }
                for row in assets
            ],
            "semantic_model": {
                "model_id": model["model_id"],
                "connection_id": model["connection_id"],
                "name": model["name"],
                "subject": model["subject"],
                "freshness": (
                    {
                        **dataset_freshness,
                        "value": watermark_value,
                        "checked_at": _now() if dataset_freshness else None,
                    }
                    if dataset_freshness
                    else None
                ),
                "scope_field": model["scope_field"],
                "scope_column": scope_column,
                "scope_rules": scope_rules,
                "status": model["status"],
                "fields": [
                    {
                        "field_id": row["field_id"],
                        "field_key": row["field_key"],
                        "kind": row["kind"],
                        "display_name": row["display_name"],
                        "description": row["description"],
                        "source_column": row["source_column"],
                        "enabled": bool(row["enabled"]),
                        "revision": int(row["revision"]),
                        "definition": json.loads(row["definition_json"]),
                    }
                    for row in fields
                ],
                "validation": validation,
            },
            "release": (
                {
                    "release_id": release["release_id"],
                    "model_revision": int(release["model_revision"]),
                    "fingerprint": release["fingerprint"],
                    "state": release["state"],
                    "published_by": release["published_by"],
                    "published_at": release["published_at"],
                    "previous_release_id": release["previous_release_id"],
                }
                if release
                else None
            ),
            "source_check": source_check,
            "health": self.health_overview(),
            "runtime_installed": bool(release),
        }

    def update_field(
        self,
        field_key: str,
        payload: dict[str, Any],
        *,
        expected_revision: int,
    ) -> dict[str, Any]:
        allowed = {"display_name", "description", "enabled", "definition"}
        unknown = sorted(set(payload) - allowed)
        if unknown:
            raise SemanticCatalogError("INVALID_FIELD_UPDATE", f"不支持字段 {unknown}")
        with state_connection(self.db_path, write=True) as conn:
            model = conn.execute(
                "SELECT revision FROM semantic_models WHERE model_id=?",
                (BUILTIN_MODEL_ID,),
            ).fetchone()
            if model is None:
                raise SemanticCatalogError("MODEL_NOT_FOUND", "语义模型不存在")
            if int(model["revision"]) != expected_revision:
                raise SemanticCatalogError(
                    "REVISION_MISMATCH", "语义模型已被其他管理员修改，请刷新后重试"
                )
            row = conn.execute(
                "SELECT * FROM semantic_fields WHERE model_id=? AND field_key=?",
                (BUILTIN_MODEL_ID, field_key),
            ).fetchone()
            if row is None:
                raise SemanticCatalogError("FIELD_NOT_FOUND", "语义字段不存在")
            values = {
                "display_name": str(payload.get("display_name", row["display_name"])).strip(),
                "description": str(payload.get("description", row["description"])).strip(),
                "enabled": int(payload.get("enabled", bool(row["enabled"]))),
            }
            if not values["display_name"]:
                raise SemanticCatalogError("INVALID_FIELD_UPDATE", "显示名称不能为空")
            definition = {**json.loads(row["definition_json"]), **payload.get("definition", {})}
            if payload.get("definition") and row["kind"] == "metric" and definition.get("operator") not in {"derived_subtract", "derived_divide"}:
                definition["custom"] = True
            if row["kind"] == "dimension" and payload.get("definition"):
                definition["column"] = definition.get("source_column") or definition.get("column")
            self._validate_definition(field_key, row["kind"], definition)
            conn.execute(
                """
                UPDATE semantic_fields
                SET display_name=?,description=?,enabled=?,revision=revision+1,updated_at=?,definition_json=?,source_column=?
                WHERE model_id=? AND field_key=?
                """,
                (
                    values["display_name"],
                    values["description"],
                    values["enabled"],
                    _now(),
                    json.dumps(definition, ensure_ascii=False, sort_keys=True),
                    definition.get("source_column") or definition.get("column"),
                    BUILTIN_MODEL_ID,
                    field_key,
                ),
            )
            changed = conn.execute(
                """
                UPDATE semantic_models
                SET status='draft',revision=revision+1,updated_at=?
                WHERE model_id=? AND revision=?
                """,
                (_now(), BUILTIN_MODEL_ID, expected_revision),
            )
            if changed.rowcount != 1:
                raise SemanticCatalogError(
                    "REVISION_MISMATCH", "语义模型已被其他管理员修改，请刷新后重试"
                )
        with state_connection(self.db_path) as conn:
            model = conn.execute(
                "SELECT revision FROM semantic_models WHERE model_id=?",
                (BUILTIN_MODEL_ID,),
            ).fetchone()
        return {
            "field": self.view_field(field_key),
            "revision": int(model["revision"]),
        }

    def set_model_connection(self, connection_id: str, *, expected_revision: int) -> dict[str, Any]:
        with state_connection(self.db_path, write=True) as conn:
            self._check_revision(conn, expected_revision)
            if conn.execute(
                "SELECT 1 FROM data_connections WHERE connection_id=?", (connection_id,)
            ).fetchone() is None:
                raise SemanticCatalogError("CONNECTION_NOT_FOUND", "数据连接不存在")
            source = conn.execute(
                "SELECT asset_id FROM data_assets WHERE connection_id=? AND name='dm_cash' AND schema_hash!='missing'",
                (connection_id,),
            ).fetchone()
            if source is None:
                raise SemanticCatalogError("VIEW_NOT_FOUND", "该连接尚无已同步的 dm_cash 视图")
            conn.execute(
                "UPDATE semantic_models SET connection_id=?,source_asset_id=? WHERE model_id=?",
                (connection_id, source["asset_id"], BUILTIN_MODEL_ID),
            )
            self._advance(conn)
        return {"connection_id": connection_id, "revision": expected_revision + 1}

    def set_scope_field(self, field_key: str, *, expected_revision: int) -> dict[str, Any]:
        with state_connection(self.db_path, write=True) as conn:
            self._check_revision(conn, expected_revision)
            field = conn.execute(
                """
                SELECT * FROM semantic_fields
                WHERE model_id=? AND field_key=? AND kind='dimension' AND enabled=1
                """,
                (BUILTIN_MODEL_ID, field_key),
            ).fetchone()
            if field is None:
                raise SemanticCatalogError(
                    "SCOPE_FIELD_INVALID", "数据权限字段必须是已启用的维度"
                )
            definition = json.loads(field["definition_json"] or "{}")
            column = str(definition.get("column") or definition.get("source_column") or "")
            if not column:
                raise SemanticCatalogError(
                    "SCOPE_FIELD_INVALID", "数据权限字段缺少来源列"
                )
            conn.execute(
                "UPDATE semantic_models SET scope_field=?,updated_at=? WHERE model_id=?",
                (field_key, _now(), BUILTIN_MODEL_ID),
            )
            self._advance(conn)
        return {"field_key": field_key, "column": column, "revision": expected_revision + 1}

    def replace_scope_rules(
        self,
        rules: list[dict[str, Any]],
        *,
        expected_revision: int,
    ) -> dict[str, Any]:
        normalized: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()
        for raw in rules:
            scope_value = str(raw.get("scope_value") or "").strip()
            field_key = str(raw.get("field_key") or "").strip()
            field_value = str(raw.get("field_value") or "").strip()
            if not scope_value or not field_key or not field_value:
                raise SemanticCatalogError(
                    "INVALID_SCOPE_RULE", "范围值、权限字段和字段值都不能为空"
                )
            if len(scope_value) > 100 or len(field_value) > 200:
                raise SemanticCatalogError("INVALID_SCOPE_RULE", "范围规则值过长")
            identity = (scope_value, field_key, field_value)
            if identity in seen:
                continue
            seen.add(identity)
            normalized.append({
                "scope_value": scope_value,
                "field_key": field_key,
                "field_value": field_value,
                "enabled": bool(raw.get("enabled", True)),
            })
        with state_connection(self.db_path, write=True) as conn:
            self._check_revision(conn, expected_revision)
            valid_fields = {
                row["field_key"]: row
                for row in conn.execute(
                    """
                    SELECT * FROM semantic_fields
                    WHERE model_id=? AND kind='dimension' AND enabled=1
                    """,
                    (BUILTIN_MODEL_ID,),
                )
            }
            for rule in normalized:
                if rule["field_key"] not in valid_fields:
                    raise SemanticCatalogError(
                        "INVALID_SCOPE_RULE",
                        f"权限字段不是已启用维度：{rule['field_key']}",
                    )
                definition = json.loads(valid_fields[rule["field_key"]]["definition_json"] or "{}")
                if not (definition.get("column") or definition.get("source_column")):
                    raise SemanticCatalogError(
                        "INVALID_SCOPE_RULE",
                        f"权限字段缺少来源列：{rule['field_key']}",
                    )
            conn.execute(
                "DELETE FROM data_scope_rules WHERE model_id=?", (BUILTIN_MODEL_ID,)
            )
            now = _now()
            for rule in normalized:
                conn.execute(
                    """
                    INSERT INTO data_scope_rules(
                        rule_id,model_id,scope_value,field_key,field_value,enabled,created_at,updated_at
                    ) VALUES (?,?,?,?,?,?,?,?)
                    """,
                    (
                        f"rule-{uuid.uuid4().hex[:12]}",
                        BUILTIN_MODEL_ID,
                        rule["scope_value"],
                        rule["field_key"],
                        rule["field_value"],
                        int(rule["enabled"]),
                        now,
                        now,
                    ),
                )
            self._advance(conn)
        return {"rules": normalized, "revision": expected_revision + 1}

    def update_asset(self, asset_name: str, payload: dict[str, Any]) -> dict[str, Any]:
        allowed = {"exposed", "display_name", "description", "grain", "expected_revision"}
        unknown = sorted(set(payload) - allowed)
        if unknown:
            raise SemanticCatalogError(
                "INVALID_ASSET_UPDATE", f"不支持对象字段 {unknown}"
            )
        if not (set(payload) - {"expected_revision"}):
            raise SemanticCatalogError("INVALID_ASSET_UPDATE", "没有需要保存的对象属性")
        if payload.get("exposed") is True and asset_name not in {"dm_cash", "dm_cash_daily", "dm_inventory"}:
            raise SemanticCatalogError(
                "NON_DM_SOURCE",
                "经营分析只能使用已注册的 DM 视图，普通表必须先建模为受控视图",
            )
        with state_connection(self.db_path, write=True) as conn:
            current = conn.execute("SELECT revision FROM semantic_models WHERE model_id=?", (BUILTIN_MODEL_ID,)).fetchone()
            if current is None or current[0] != payload.get("expected_revision"):
                raise SemanticCatalogError("REVISION_MISMATCH", "配置已变化，请刷新后重试")
            model = conn.execute(
                "SELECT connection_id FROM semantic_models WHERE model_id=?",
                (BUILTIN_MODEL_ID,),
            ).fetchone()
            connection_id = model["connection_id"] if model is not None else BUILTIN_CONNECTION_ID
            row = conn.execute(
                "SELECT * FROM data_assets WHERE connection_id=? AND name=?",
                (connection_id, asset_name),
            ).fetchone()
            if row is None:
                raise SemanticCatalogError("ASSET_NOT_FOUND", "数据对象不存在")
            updates: list[str] = []
            values: list[Any] = []
            for key in ("display_name", "description", "grain"):
                if key in payload:
                    updates.append(f"{key}=?")
                    values.append(str(payload[key] or "").strip())
            if "exposed" in payload:
                updates.append("exposed=?")
                values.append(int(bool(payload["exposed"])))
            conn.execute(
                f"UPDATE data_assets SET {', '.join(updates)} WHERE asset_id=?",
                (*values, row["asset_id"]),
            )
            conn.execute(
                """
                UPDATE data_connections SET revision=revision+1,updated_at=?
                WHERE connection_id=?
                """,
                (_now(), connection_id),
            )
            self._advance(conn)
        return {
            "asset_id": row["asset_id"],
            "name": asset_name,
            "object_type": row["object_type"],
            "display_name": payload.get("display_name", row["display_name"]),
            "description": payload.get("description", row["description"]),
            "grain": payload.get("grain", row["grain"]),
            "exposed": bool(payload.get("exposed", row["exposed"])),
            "eligible_for_agent": row["name"] in {"dm_cash", "dm_cash_daily", "dm_inventory"},
        }

    def view_field(self, field_key: str) -> dict[str, Any]:
        with state_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM semantic_fields WHERE model_id=? AND field_key=?",
                (BUILTIN_MODEL_ID, field_key),
            ).fetchone()
        if row is None:
            raise SemanticCatalogError("FIELD_NOT_FOUND", "语义字段不存在")
        return {
            "field_id": row["field_id"],
            "field_key": row["field_key"],
            "kind": row["kind"],
            "display_name": row["display_name"],
            "description": row["description"],
            "source_column": row["source_column"],
            "enabled": bool(row["enabled"]),
            "revision": int(row["revision"]),
            "definition": json.loads(row["definition_json"]),
        }

    def _snapshot(self) -> tuple[dict[str, Any], str, int]:
        with state_connection(self.db_path) as conn:
            model = conn.execute(
                "SELECT * FROM semantic_models WHERE model_id=?", (BUILTIN_MODEL_ID,)
            ).fetchone()
            rows = conn.execute(
                "SELECT * FROM semantic_fields WHERE model_id=? AND enabled=1",
                (BUILTIN_MODEL_ID,),
            ).fetchall()
            asset_rows = conn.execute(
                "SELECT name, schema_hash FROM data_assets WHERE connection_id=?",
                (model["connection_id"],) if model is not None else (BUILTIN_CONNECTION_ID,),
            ).fetchall()
            rule_rows = conn.execute(
                """
                SELECT scope_value,field_key,field_value,enabled
                FROM data_scope_rules
                WHERE model_id=? AND enabled=1
                ORDER BY scope_value,field_key,field_value
                """,
                (BUILTIN_MODEL_ID,),
            ).fetchall()
            masking_rows = conn.execute(
                """
                SELECT a.name AS view_name,c.column_name,c.pii_masking
                FROM data_columns c JOIN data_assets a ON a.asset_id=c.asset_id
                WHERE a.connection_id=? AND c.pii_level>0
                """,
                (model["connection_id"],) if model is not None else (BUILTIN_CONNECTION_ID,),
            ).fetchall()
        if model is None:
            raise SemanticCatalogError("MODEL_NOT_FOUND", "语义模型不存在")
        dimensions: dict[str, Any] = {}
        bindings: list[dict[str, Any]] = []
        terms: dict[str, str] = {}
        aggregates: dict[str, Any] = {}
        for row in sorted(rows, key=lambda item: (item["kind"] != "dimension", item["field_key"])):
            definition = json.loads(row["definition_json"])
            self._validate_definition(row["field_key"], row["kind"], definition)
            if set(definition.get("supported_dimensions") or ()) - {r["field_key"] for r in rows if r["kind"] == "dimension"}:
                # Disabled known dimensions are removed on publication; typos
                # must not silently disappear from a newly entered definition.
                with state_connection(self.db_path) as check:
                    known = {r[0] for r in check.execute("SELECT field_key FROM semantic_fields WHERE kind='dimension'")}
                if set(definition.get("supported_dimensions") or ()) - known:
                    raise SemanticRegistryError("UNKNOWN_DIMENSION", "所选维度不存在")
            if row["kind"] == "dimension":
                dimensions[row["field_key"]] = {**definition, "label": row["display_name"], "description": row["description"]}
            else:
                binding = {
                    "metric_id": row["field_key"],
                    "operator": definition.get("operator"),
                    "supported_dimensions": [
                        dim
                        for dim in (definition.get("supported_dimensions") or ())
                        if dim in dimensions
                    ],
                }
                for key in ("source_view", "source_column", "bases", "entity_key"):
                    if definition.get(key) not in (None, "", []):
                        binding[key] = definition[key]
                bindings.append(binding)
                for term in (row["display_name"], *(definition.get("aliases") or ())):
                    word = str(term).strip()
                    if not word:
                        continue
                    owner = terms.get(word)
                    if owner is not None and owner != row["field_key"]:
                        raise SemanticRegistryError(
                            "DUPLICATE_TERM",
                            f"业务名称「{word}」同时指向 {owner} 与 {row['field_key']}",
                        )
                    terms[word] = row["field_key"]
        # Metric bindings may only reference dimensions that are enabled in the
        # same publication.
        for binding in bindings:
            binding["supported_dimensions"] = [
                dim for dim in binding["supported_dimensions"] if dim in dimensions
            ]
        scope_field = str(model["scope_field"] or "region")
        scope_meta = dimensions.get(scope_field) or dimensions.get("region") or {}
        scope_column = str(scope_meta.get("column") or "region_code")
        scope_rules: list[dict[str, str]] = []
        for row in rule_rows:
            dim = dimensions.get(row["field_key"])
            if not isinstance(dim, dict) or not dim.get("column"):
                raise SemanticRegistryError(
                    "SCOPE_FIELD_INVALID",
                    f"范围规则引用了不可用维度：{row['field_key']}",
                )
            scope_rules.append({
                "scope_value": str(row["scope_value"]),
                "field_key": str(row["field_key"]),
                "field_value": str(row["field_value"]),
                "column": str(dim["column"]),
                "enabled": True,
            })
        masked_columns: dict[str, list[str]] = {}
        for row in masking_rows:
            if row["pii_masking"]:
                masked_columns.setdefault(str(row["view_name"]), []).append(str(row["column_name"]))
        try:
            packaged = yaml.safe_load(
                semantic_model_path().read_text(encoding="utf-8")
            ) or {}
        except (OSError, yaml.YAMLError):
            packaged = {}
        enabled_metrics = {str(row["field_key"]) for row in rows if row["kind"] == "metric"}
        for view, raw in (packaged.get("aggregates") or {}).items():
            if not isinstance(raw, dict):
                continue
            metrics = {
                str(mid): definition
                for mid, definition in (raw.get("metrics") or {}).items()
                if str(mid) in enabled_metrics
            }
            if not metrics:
                continue
            aggregates[str(view)] = {
                "source_view": str(raw.get("source_view") or ""),
                "dimensions": [
                    str(dim)
                    for dim in (raw.get("dimensions") or ())
                    if str(dim) in dimensions
                ],
                "metrics": metrics,
            }
        snapshot = {
            "version": "v1",
            "id": model["model_id"],
            "revision": int(model["revision"]),
            "subject": model["subject"],
            "connection_id": model["connection_id"],
            "scope_field": scope_field,
            "scope_column": scope_column,
            "scope_rules": scope_rules,
            "masked_columns": masked_columns,
            "asset_fingerprints": {
                str(row["name"]): str(row["schema_hash"])
                for row in asset_rows
                if row["schema_hash"] not in (None, "", "missing")
            },
            "view_refs": sorted(
                {
                    str(binding.get("source_view"))
                    for binding in bindings
                    if binding.get("source_view")
                }
            ),
            "dimensions": dimensions,
            "terms": terms,
            "metric_bindings": bindings,
            "aggregates": aggregates,
        }
        snapshot["catalog"] = self._catalog_snapshot(
            rows, dimensions, int(model["revision"]), scope_field, scope_column, scope_rules
        )
        return snapshot, _sha_json(snapshot), int(model["revision"])

    @staticmethod
    def _catalog_snapshot(
        rows,
        dimensions,
        revision,
        scope_field="region",
        scope_column="region_code",
        scope_rules=None,
    ):
        catalog_data = copy.deepcopy(yaml.safe_load(catalog_path().read_text(encoding="utf-8")))
        catalog_data["dimensions"] = dimensions
        catalog_data["scope_field"] = scope_field
        catalog_data["scope_column"] = scope_column
        catalog_data["scope_rules"] = list(scope_rules or ())
        catalog_data["version"] = f"semantic-r{revision}"
        selected = {}
        for row in rows:
            if row["kind"] != "metric":
                continue
            definition = json.loads(row["definition_json"])
            key = row["field_key"]
            raw = copy.deepcopy(catalog_data["metrics"].get(key, {}))
            raw.update(name=row["display_name"], aliases=definition.get("aliases", []),
                       business_definition=row["description"], dimensions=[d for d in definition.get("supported_dimensions", []) if d in dimensions])
            if definition.get("operator") not in {"derived_subtract", "derived_divide"}:
                old = raw.get("computation") or {}
                operator = definition["operator"]
                raw["computation"] = {"kind": "count_distinct" if operator == "distinct_by_key" else operator,
                    "subject": "cash" if definition["source_view"] == "dm_cash" else "inventory",
                    "measure": definition["source_column"], "event_types": definition.get("event_types", old.get("event_types", []))}
            raw.setdefault("grain", "transaction")
            raw.setdefault("time_axis", "payment" if definition.get("source_view", "dm_cash") == "dm_cash" else "occurred")
            raw["unit"] = definition.get("unit", raw.get("unit", "count"))
            raw.setdefault("formula", row["description"] or row["display_name"])
            raw.setdefault("excludes_rules", {"exclude_source_prefixes": ["test-"]})
            if definition.get("custom"):
                comp = raw.get("computation") or {}
                rule = row["description"] or f"{definition.get('operator')}({comp.get('measure', '')})，事件：{','.join(comp.get('event_types') or []) or '全部'}"
                raw["formula"] = rule
                raw["caliber"] = {"definition": rule}
                raw["versions"] = [{"semver": f"{revision}.0.0", "valid_from": "1970-01-01", "status": "active",
                                    "definition": rule}]
            selected[key] = raw
        catalog_data["metrics"] = selected
        return json.loads(json.dumps(catalog_data, default=str))

    @staticmethod
    def _diff_release_snapshots(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
        before_metrics = (before.get("catalog") or {}).get("metrics") or {}
        after_metrics = (after.get("catalog") or {}).get("metrics") or {}
        before_dimensions = before.get("dimensions") or {}
        after_dimensions = after.get("dimensions") or {}
        common_metrics = sorted(set(before_metrics) & set(after_metrics))
        common_dimensions = sorted(set(before_dimensions) & set(after_dimensions))
        metrics_changed = [
            key for key in common_metrics if _sha_json(before_metrics[key]) != _sha_json(after_metrics[key])
        ]
        dimensions_changed = [
            key for key in common_dimensions
            if _sha_json(before_dimensions[key]) != _sha_json(after_dimensions[key])
        ]
        before_views = set(before.get("view_refs") or [])
        after_views = set(after.get("view_refs") or [])
        metrics_removed = sorted(set(before_metrics) - set(after_metrics))
        scope_changed = any(before.get(key) != after.get(key)
                            for key in ("scope_field", "scope_column", "scope_rules"))
        return {
            "scope_changed": scope_changed,
            "connection_changed": before.get("connection_id") != after.get("connection_id"),
            "connection_before": before.get("connection_id"),
            "connection_after": after.get("connection_id"),
            "views_added": sorted(after_views - before_views),
            "views_removed": sorted(before_views - after_views),
            "metrics_added": sorted(set(after_metrics) - set(before_metrics)),
            "metrics_removed": metrics_removed,
            "metrics_changed": metrics_changed,
            "dimensions_added": sorted(set(after_dimensions) - set(before_dimensions)),
            "dimensions_removed": sorted(set(before_dimensions) - set(after_dimensions)),
            "dimensions_changed": dimensions_changed,
            "impacted_metrics": sorted(set(before_metrics) | set(after_metrics))
            if scope_changed else sorted(set(metrics_changed) | set(metrics_removed)),
            "has_changes": any(
                (
                    before.get("connection_id") != after.get("connection_id"),
                    before_views != after_views,
                    before_metrics != after_metrics,
                    before_dimensions != after_dimensions,
                    scope_changed,
                )
            ),
        }

    def release_impact(self) -> dict[str, Any]:
        """Read-only preview of the current draft against the active release."""
        with state_connection(self.db_path) as conn:
            active = conn.execute(
                """
                SELECT * FROM semantic_releases
                WHERE model_id=? AND runtime_active=1
                ORDER BY published_at DESC LIMIT 1
                """,
                (BUILTIN_MODEL_ID,),
            ).fetchone()
        base: dict[str, Any] = {
            "active_release_id": active["release_id"] if active else None,
            "active_release_revision": int(active["model_revision"]) if active else None,
            "active_fingerprint": active["fingerprint"] if active else None,
            "previous_release_id": active["previous_release_id"] if active else None,
            "draft_valid": False,
            "draft_fingerprint": "",
            "diff": None,
            "impacted_sessions": 0,
        }
        try:
            draft, draft_fingerprint, _revision = self._snapshot()
        except (SemanticCatalogError, SemanticRegistryError, OSError, yaml.YAMLError) as exc:
            base["error"] = {
                "code": getattr(exc, "code", "SEMANTIC_VALIDATION_FAILED"),
                "message": getattr(exc, "message", str(exc)),
            }
            return base
        validation = self.validate(BUILTIN_MODEL_ID)
        base["draft_valid"] = validation["valid"]
        base["draft_fingerprint"] = draft_fingerprint
        if not validation["valid"]:
            base["error"] = validation["errors"][0] if validation["errors"] else {
                "code": "SEMANTIC_VALIDATION_FAILED",
                "message": "语义模型校验失败",
            }
        if active is None:
            base["diff"] = self._diff_release_snapshots({}, draft)
            base["active_dependencies"] = None
            try:
                base["draft_dependencies"] = self._dependency_summary(draft, None)
            except (SemanticCatalogError, SemanticRegistryError, OSError, ValueError):
                base["draft_dependencies"] = None
            base["recent_releases"] = self._recent_release_summaries()
            return base
        active_snapshot = json.loads(active["snapshot_json"])
        base["diff"] = self._diff_release_snapshots(active_snapshot, draft)
        base["active_dependencies"] = self._dependency_summary(active_snapshot, active)
        try:
            base["draft_dependencies"] = self._dependency_summary(draft, None)
        except (SemanticCatalogError, SemanticRegistryError, OSError, ValueError):
            base["draft_dependencies"] = None
        base["recent_releases"] = self._recent_release_summaries()
        try:
            with state_connection(self.db_path) as conn:
                row = conn.execute(
                    """
                    SELECT COUNT(DISTINCT thread_id) AS count
                    FROM query_results
                    WHERE json_extract(dependencies_json, '$.semantic_release_id')=?
                    """,
                    (active["release_id"],),
                ).fetchone()
        except sqlite3.Error:
            try:
                with state_connection(self.db_path) as conn:
                    row = conn.execute(
                        """
                        SELECT COUNT(DISTINCT thread_id) AS count
                        FROM query_results
                        WHERE dependencies_json LIKE ?
                        """,
                        (f'%{active["release_id"]}%',),
                    ).fetchone()
            except sqlite3.Error:
                row = None
        base["impacted_sessions"] = int(row["count"] or 0) if row is not None else 0
        return base

    def _dependency_summary(self, snapshot: dict[str, Any], release: Any) -> dict[str, Any]:
        """Describe the exact connection, objects and bindings of one release."""
        metrics: list[dict[str, Any]] = []
        catalog_metrics = (snapshot.get("catalog") or {}).get("metrics") or {}
        for binding in snapshot.get("metric_bindings") or []:
            metric_id = str(binding.get("metric_id") or "")
            meta = catalog_metrics.get(metric_id) or {}
            metrics.append({
                "metric_id": metric_id,
                "display_name": str(meta.get("name") or metric_id),
                "operator": str(binding.get("operator") or ""),
                "source_view": binding.get("source_view"),
                "source_column": binding.get("source_column"),
                "bases": list(binding.get("bases") or []),
            })
        dimensions = [
            {
                "field_key": str(name),
                "label": str(raw.get("label") or name),
                "column": str(raw.get("column") or ""),
                "type": str(raw.get("type") or "string"),
            }
            for name, raw in sorted((snapshot.get("dimensions") or {}).items())
        ]
        fingerprints = snapshot.get("asset_fingerprints") or {}
        views = [
            {"name": str(name), "fingerprint": fingerprints.get(str(name))}
            for name in snapshot.get("view_refs") or []
        ]
        connection_id = str(snapshot.get("connection_id") or "")
        with state_connection(self.db_path) as conn:
            connection_row = conn.execute(
                "SELECT connection_id,name,connector,database_name,enabled,status FROM data_connections WHERE connection_id=?",
                (connection_id,),
            ).fetchone()
        connection = {
            "connection_id": connection_id,
            "name": connection_row["name"] if connection_row is not None else connection_id,
            "connector": connection_row["connector"] if connection_row is not None else "",
            "database_name": connection_row["database_name"] if connection_row is not None else "",
            "enabled": bool(connection_row["enabled"]) if connection_row is not None else False,
            "status": connection_row["status"] if connection_row is not None else "missing",
        }
        scope_rules = list(snapshot.get("scope_rules") or [])
        masked_columns = sorted(
            f"{view}.{column}"
            for view, columns in (snapshot.get("masked_columns") or {}).items()
            for column in columns
        )
        release_meta = {
            "release_id": release["release_id"] if release is not None else None,
            "model_revision": int(release["model_revision"]) if release is not None else int(snapshot.get("revision") or 0),
            "fingerprint": release["fingerprint"] if release is not None else None,
            "state": release["state"] if release is not None else "draft",
            "published_at": release["published_at"] if release is not None else None,
            "published_by": release["published_by"] if release is not None else None,
            "previous_release_id": release["previous_release_id"] if release is not None else None,
        }
        return {
            "release": release_meta,
            "connection": connection,
            "views": views,
            "metrics": sorted(metrics, key=lambda item: item["metric_id"]),
            "dimensions": dimensions,
            "scope": {
                "field": str(snapshot.get("scope_field") or "region"),
                "column": str(snapshot.get("scope_column") or "region_code"),
                "rule_count": len(scope_rules),
                "rules": scope_rules,
            },
            "masked_columns": masked_columns,
            "terms_count": len(snapshot.get("terms") or {}),
        }

    def _recent_release_summaries(self, limit: int = 5) -> list[dict[str, Any]]:
        with state_connection(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT release_id,model_revision,fingerprint,state,published_at,
                       published_by,previous_release_id,snapshot_json
                FROM semantic_releases
                WHERE model_id=?
                ORDER BY published_at DESC LIMIT ?
                """,
                (BUILTIN_MODEL_ID, int(limit)),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            snapshot = json.loads(row["snapshot_json"] or "{}")
            result.append({
                "release_id": row["release_id"],
                "model_revision": int(row["model_revision"]),
                "fingerprint": row["fingerprint"],
                "state": row["state"],
                "published_at": row["published_at"],
                "published_by": row["published_by"],
                "previous_release_id": row["previous_release_id"],
                "metrics": len(snapshot.get("metric_bindings") or []),
                "views": len(snapshot.get("view_refs") or []),
                "connection_id": snapshot.get("connection_id"),
            })
        return result

    def validate(self, model_id: str) -> dict[str, Any]:
        if model_id != BUILTIN_MODEL_ID:
            raise SemanticCatalogError("MODEL_NOT_FOUND", "语义模型不存在")
        try:
            snapshot, fingerprint, _revision = self._snapshot()
            view_refs = snapshot.get("view_refs") or []
            connection_id = str(snapshot["connection_id"])
            if view_refs:
                placeholders = ",".join("?" for _ in view_refs)
                with state_connection(self.db_path) as conn:
                    enabled_views = {
                        row["name"]
                        for row in conn.execute(
                            f"""
                            SELECT name FROM data_assets
                            WHERE connection_id=? AND exposed=1 AND schema_hash != 'missing'
                              AND name IN ({placeholders})
                            """,
                            (connection_id, *view_refs),
                        )
                    }
                missing = sorted(set(view_refs) - enabled_views)
                if missing:
                    raise SemanticRegistryError(
                        "SOURCE_NOT_EXPOSED",
                        f"来源视图未开放给 Agent：{', '.join(missing)}",
                    )
                unsynced = [v for v in view_refs if not snapshot["asset_fingerprints"].get(v)]
                if unsynced:
                    raise SemanticRegistryError(
                        "SOURCE_NOT_SYNCED",
                        f"来源视图缺少结构指纹，请重新同步：{', '.join(sorted(unsynced))}",
                    )
            with state_connection(self.db_path) as conn:
                visible_columns = {
                    (r["asset_id"].split(":", 1)[1], r["column_name"]): r
                    for r in conn.execute(
                        """
                        SELECT c.asset_id, c.column_name, c.display_name,
                               c.description, c.physical_comment, c.exposed
                        FROM data_columns c JOIN data_assets a ON a.asset_id=c.asset_id
                        WHERE c.exposed=1 AND a.exposed=1 AND a.connection_id=?
                        """,
                        (connection_id,),
                    )
                }
            required = {(v, "region_code") for v in view_refs}
            required.update((v, "attributed_date" if v == "dm_cash" else "business_date") for v in view_refs)
            required.update(
                (view, column)
                for (view, column), row in visible_columns.items()
                if row["exposed"]
            )
            for binding in snapshot["metric_bindings"]:
                v = binding.get("source_view")
                if not v:
                    continue
                required.update((v, c) for c in (binding["source_column"], "event_type", "source_ref"))
                required.update((v, d["column"]) for name, d in snapshot["dimensions"].items() if name in binding["supported_dimensions"])
            for rule in snapshot.get("scope_rules") or []:
                required.update((v, rule["column"]) for v in view_refs)
            if required - set(visible_columns):
                raise SemanticRegistryError("COLUMN_NOT_EXPOSED", "指标使用了未勾选或已移除的字段，请启用字段或停用对应指标")
            unannotated = sorted(
                f"{view}.{column}"
                for view, column in required
                if not any(
                    str(visible_columns[(view, column)][key] or "").strip()
                    for key in ("display_name", "description", "physical_comment")
                )
            )
            if unannotated:
                raise SemanticRegistryError(
                    "COLUMN_ANNOTATION_MISSING",
                    "以下关键字段缺少中文名或描述，请先补充元数据："
                    + "、".join(unannotated),
                )
            self._model_from_snapshot(snapshot)
            return {"valid": True, "fingerprint": fingerprint, "errors": []}
        except (SemanticCatalogError, SemanticRegistryError, OSError, yaml.YAMLError) as exc:
            code = getattr(exc, "code", "SEMANTIC_VALIDATION_FAILED")
            message = getattr(exc, "message", str(exc))
            return {
                "valid": False,
                "fingerprint": "",
                "errors": [{"code": code, "message": message}],
            }

    def publish(
        self,
        *,
        expected_revision: int,
        published_by: str,
        install_model: Any | None = None,
    ) -> dict[str, Any]:
        with self.lock:
            return self._publish(expected_revision=expected_revision, published_by=published_by, install_model=install_model)

    def _publish(self, *, expected_revision, published_by, install_model):
        validation = self.validate(BUILTIN_MODEL_ID)
        if not validation["valid"]:
            raise SemanticCatalogError(
                "SEMANTIC_VALIDATION_FAILED",
                validation["errors"][0]["message"] if validation["errors"] else "语义模型校验失败",
            )
        snapshot, fingerprint, revision = self._snapshot()
        if revision != expected_revision:
            raise SemanticCatalogError(
                "REVISION_MISMATCH", "语义模型已被其他管理员修改，请刷新后重试"
            )
        release_id = f"sem-{uuid.uuid4().hex[:12]}"
        now = _now()
        prepared_runtime = (
            install_model(snapshot=snapshot, release_id=release_id,
                          revision=revision, published_by=published_by)
            if install_model is not None else None
        )
        previous = None
        with state_connection(self.db_path, write=True) as conn:
            self._check_revision(conn, expected_revision)
            previous = conn.execute(
                """
                SELECT release_id FROM semantic_releases
                WHERE model_id=? AND runtime_active=1
                ORDER BY published_at DESC LIMIT 1
                """,
                (BUILTIN_MODEL_ID,),
            ).fetchone()
            conn.execute(
                """
                UPDATE semantic_releases
                SET state='superseded',runtime_active=0
                WHERE model_id=? AND runtime_active=1
                """,
                (BUILTIN_MODEL_ID,),
            )
            conn.execute(
                """
                INSERT INTO semantic_releases(
                    release_id,model_id,model_revision,fingerprint,state,
                    runtime_active,published_by,published_at,snapshot_json,
                    previous_release_id
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    release_id,
                    BUILTIN_MODEL_ID,
                    revision,
                    fingerprint,
                    "active",
                    1,
                    published_by,
                    now,
                    json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
                    previous["release_id"] if previous else None,
                ),
            )
            conn.execute(
                """
                UPDATE semantic_models SET status='published',updated_at=?
                WHERE model_id=?
                """,
                (now, BUILTIN_MODEL_ID),
            )
        if prepared_runtime is not None:
            if not callable(prepared_runtime):
                raise SemanticCatalogError("RUNTIME_INSTALL_FAILED", "运行时准备协议无效")
            prepared_runtime()
        return {
            "release": {
                "release_id": release_id,
                "model_revision": revision,
                "fingerprint": fingerprint,
                "state": "active",
                "published_by": published_by,
                "published_at": now,
            },
            "runtime_installed": prepared_runtime is not None,
        }

    def rollback(
        self,
        *,
        expected_revision: int,
        published_by: str,
        install_model: Any | None = None,
    ) -> dict[str, Any]:
        with self.lock:
            with state_connection(self.db_path) as conn:
                self._check_revision(conn, expected_revision)
                active = conn.execute(
                    """
                    SELECT * FROM semantic_releases
                    WHERE model_id=? AND runtime_active=1
                    ORDER BY published_at DESC LIMIT 1
                    """,
                    (BUILTIN_MODEL_ID,),
                ).fetchone()
                if active is None:
                    raise SemanticCatalogError("NO_ACTIVE_RELEASE", "没有可回滚的活动发布")
                previous_id = active["previous_release_id"]
                if not previous_id:
                    raise SemanticCatalogError("NO_PREVIOUS_RELEASE", "没有上一发布可回滚")
                previous = conn.execute(
                    "SELECT * FROM semantic_releases WHERE release_id=?",
                    (previous_id,),
                ).fetchone()
            if previous is None:
                raise SemanticCatalogError("PREVIOUS_RELEASE_MISSING", "上一发布记录不存在")
            snapshot = json.loads(previous["snapshot_json"])
            release_id = f"sem-rb-{uuid.uuid4().hex[:12]}"
            now = _now()
            prepared_runtime = (
                install_model(
                    snapshot=snapshot,
                    release_id=release_id,
                    revision=int(previous["model_revision"]),
                    published_by=published_by,
                )
                if install_model is not None
                else None
            )
            with state_connection(self.db_path, write=True) as conn:
                self._check_revision(conn, expected_revision)
                conn.execute(
                    "UPDATE semantic_releases SET state='superseded',runtime_active=0 WHERE release_id=?",
                    (active["release_id"],),
                )
                conn.execute(
                    """
                    INSERT INTO semantic_releases(
                        release_id,model_id,model_revision,fingerprint,state,
                        runtime_active,published_by,published_at,snapshot_json,
                        previous_release_id
                    ) VALUES (?,?,?,?,?,?,?,?,?,NULL)
                    """,
                    (
                        release_id,
                        BUILTIN_MODEL_ID,
                        int(previous["model_revision"]),
                        previous["fingerprint"],
                        "active",
                        1,
                        published_by,
                        now,
                        previous["snapshot_json"],
                    ),
                )
                conn.execute(
                    "UPDATE semantic_models SET status='published',updated_at=? WHERE model_id=?",
                    (now, BUILTIN_MODEL_ID),
                )
            if prepared_runtime is not None:
                if not callable(prepared_runtime):
                    raise SemanticCatalogError("RUNTIME_INSTALL_FAILED", "运行时准备协议无效")
                prepared_runtime()
            return {
                "release": {
                    "release_id": release_id,
                    "model_revision": int(previous["model_revision"]),
                    "fingerprint": previous["fingerprint"],
                    "state": "active",
                    "published_by": published_by,
                    "published_at": now,
                },
                "runtime_installed": prepared_runtime is not None,
            }

    def restore_runtime(self, release_service: Any) -> bool:
        with state_connection(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT * FROM semantic_releases
                WHERE runtime_active=1
                ORDER BY published_at DESC LIMIT 1
                """
            ).fetchone()
        if row is None:
            return False
        snapshot = json.loads(row["snapshot_json"])
        installed = bool(
            self.install_snapshot(
                release_service,
                snapshot=snapshot,
                release_id=row["release_id"],
                revision=int(row["model_revision"]),
                published_by=row["published_by"],
            )
        )
        return installed

    @staticmethod
    def prepare_runtime(
        release_service: Any,
        *,
        snapshot: dict[str, Any],
        release_id: str,
        revision: int,
        published_by: str,
    ):
        if release_service is None:
            return None
        model = SemanticCatalogStore._model_from_snapshot(snapshot)
        prepared = release_service.prepare_persisted_model(
            model,
            release_id=release_id,
            revision=revision,
            created_by=published_by,
        )
        return lambda: release_service.commit_persisted_model(prepared)

    @staticmethod
    def install_snapshot(
        release_service: Any,
        *,
        snapshot: dict[str, Any],
        release_id: str,
        revision: int,
        published_by: str,
    ) -> bool:
        if release_service is None:
            return False
        model = SemanticCatalogStore._model_from_snapshot(snapshot)
        release_service.install_persisted_model(
            model,
            release_id=release_id,
            revision=revision,
            created_by=published_by,
        )
        return True

    @staticmethod
    def _model_from_snapshot(snapshot):
        from ..analysis.semantic_registry import SemanticModel, MetricBinding, DimensionDef
        from ..analysis.catalog import render_aggregation, render_excludes
        from ..data.dm_views import _VIEW_COLUMNS
        if "catalog" in snapshot:
            catalog = catalog_from_data(snapshot["catalog"])
            dimensions = {k: DimensionDef(k, v["column"], v.get("type", "string")) for k, v in snapshot["dimensions"].items()}
            bindings = {}
            if not catalog.metrics:
                raise SemanticRegistryError("EMPTY_MODEL", "请至少启用一个指标")
            for raw in snapshot["metric_bindings"]:
                key = raw["metric_id"]
                metric = catalog.get(key)
                source, column = raw.get("source_view"), raw.get("source_column")
                if source and (source not in _VIEW_COLUMNS or column not in _VIEW_COLUMNS[source]):
                    raise SemanticRegistryError("SOURCE_COLUMN_MISSING", "来源字段不可用")
                bases = tuple(raw.get("bases") or ())
                if raw["operator"] in {"derived_subtract", "derived_divide"} and any(b not in catalog.metrics for b in bases):
                    raise SemanticRegistryError("BASE_MISSING", "派生指标依赖的基础指标已停用")
                version = metric.versions[-1]
                bindings[key] = MetricBinding(metric_id=key, operator=raw["operator"], source_view=source,
                    source_column=column, unit=metric.unit, grain=metric.grain, time_axis=metric.time_axis,
                    caliber_version=metric.current_semver, effective_range=(version.valid_from.isoformat(), None),
                    supported_dimensions=tuple(raw["supported_dimensions"]), bases=bases,
                    entity_key=column if raw["operator"] == "distinct_by_key" else None,
                    agg_sql=render_aggregation(metric.computation) if metric.computation else "",
                    excludes_where=render_excludes(metric.excludes_rules))
            return SemanticModel(
                snapshot["id"],
                snapshot["revision"],
                snapshot["subject"],
                tuple(snapshot["view_refs"]),
                bindings,
                dimensions,
                snapshot["terms"],
                snapshot.get("aggregates") or {},
            )
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".yaml",
            prefix="semantic-release-",
            encoding="utf-8",
            delete=False,
        ) as handle:
            yaml.safe_dump(snapshot, handle, allow_unicode=True, sort_keys=False)
            temp_path = Path(handle.name)
        try:
            model = load_semantic_model(temp_path)
        finally:
            temp_path.unlink(missing_ok=True)
        return model
