"""Dataset-bound product capabilities; definitions alone are not executable."""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.identity import Identity
from ..data.connectors import ACTIVE_DB_CONNECTOR
from ..data.dm_views import verify_published_views
from .catalog import MetricCatalog, resolve_scope_conditions

if TYPE_CHECKING:
    from ..core.contracts import RequestContext
    from .query_spec import QuerySpec


@dataclass(frozen=True)
class MetricCapability:
    metric_id: str
    available: bool
    dimensions: tuple[str, ...]
    reason: str | None


_CASH = frozenset({"M01", "M02", "M03", "M04", "M06"})
_FLOW = frozenset({"M08", "M09", "M12", "M20", "M21"})
_CASH_DIMS = {"region": "region_code", "branch": "branch_code", "store": "store_code", "channel": "channel"}
_INV_DIMS = {"region": "region_code", "sku": "sku_id", "location": "location_id"}


def dataset_fingerprint(database_path: Path) -> str:
    """Bind short-lived query caches to file content, including committed WAL pages."""
    path = Path(database_path).resolve()
    digest = hashlib.sha256(str(path).encode())
    for file in (path, Path(str(path) + "-wal")):
        if file.exists():
            with file.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
    return digest.hexdigest()


def _open_probe(database_path: Path):
    """Use the request-bound published connection, else the local SQLite file."""
    active = ACTIVE_DB_CONNECTOR.get()
    if active is not None:
        return active.open_readonly()
    path = Path(database_path)
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _columns(conn, table: str) -> set[str]:
    if hasattr(conn, "column_names"):
        return set(conn.column_names(table))
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _computable(mid: str, catalog: MetricCatalog, seen: frozenset[str] = frozenset()) -> bool:
    if mid in seen or mid not in catalog.metrics:
        return False
    definition = catalog.get(mid)
    if mid in {"M03", "M06"}:
        from .compiler import DERIVED_METRICS
        bases = DERIVED_METRICS[mid]
        return tuple(definition.derived_from) == bases and all(_computable(base, catalog, seen | {mid}) for base in bases)
    comp = definition.computation
    if mid not in _CASH | _FLOW and comp is not None:
        return comp.kind in {"sum", "count", "count_distinct"} and comp.subject in {"cash", "inventory"}
    return (comp is not None and comp.kind in {"sum", "count_distinct"}
            and comp.subject == ("cash" if mid in _CASH else "inventory")
            and comp.measure in ({"amount_cent", "source_ref"} if mid in _CASH else {"qty"}))


def _subject_state(
    conn,
    subject: str,
    identity: Identity,
    drift: dict[str, str],
    scope_column: str = "region_code",
    scope_regions: set[str] | None = None,
) -> tuple[bool, set[str]]:
    view = "dm_cash" if subject == "cash" else "dm_inventory"
    columns = _columns(conn, view)
    dimmap = _CASH_DIMS if subject == "cash" else _INV_DIMS
    dims = {d for d, col in dimmap.items() if col in columns}
    required = ({"event_type", "amount_cent", "source_ref", "region_code", "attributed_date"} if subject == "cash" else {"event_type", "qty", "sku_id", "location_id", "region_code", "business_date"})
    if view in drift or not required <= columns:
        return False, dims
    global_scope = bool({"CN-ALL", "*"} & set(identity.data_scopes))
    # 本地演示库沿用严格契约：缺维表 = 数据契约未就绪。
    # 外部库允许先只提供 DM 视图，有 dim_* 时再做编码完整性校验。
    strict_dims = getattr(conn, "dialect", "sqlite") == "sqlite"
    if scope_column == "region_code" and "region_code" in _columns(conn, "dim_region"):
        regions = {row[0] for row in conn.execute("SELECT region_code FROM dim_region")}
        if not global_scope and scope_regions is None and not regions.intersection(identity.data_scopes):
            return False, dims
        if not global_scope and scope_regions is not None and not scope_regions <= regions:
            return False, dims
        if conn.execute(
            f"SELECT 1 FROM {view} v LEFT JOIN dim_region d ON v.region_code=d.region_code "
            "WHERE d.region_code IS NULL AND NOT (v.region_code='CN-ALL' AND :global_scope) LIMIT 1",
            {"global_scope": global_scope},
        ).fetchone():
            return False, dims
    elif strict_dims and scope_column == "region_code":
        return False, dims
    if subject == "inventory":
        loccols = _columns(conn, "dim_location")
        skucols = _columns(conn, "dim_sku")
        if {"location_code", "region_code"} <= loccols and "sku_code" in skucols:
            if conn.execute("SELECT 1 FROM dm_inventory v LEFT JOIN dim_location d ON v.location_id=d.location_code LEFT JOIN dim_sku s ON v.sku_id=s.sku_code WHERE d.location_code IS NULL OR v.region_code != d.region_code OR s.sku_code IS NULL LIMIT 1").fetchone():
                return False, dims
        elif strict_dims:
            return False, dims
    else:
        for dimension, table, column in (("branch", "dim_branch", "branch_code"), ("store", "dim_store", "store_code")):
            if column not in _columns(conn, table):
                dims.discard(dimension)
                continue
            try:
                unknown = conn.execute(
                    f"SELECT 1 FROM dm_cash v LEFT JOIN {table} d ON v.{column}=d.{column} "
                    f"WHERE d.{column} IS NULL LIMIT 1"
                ).fetchone()
            except Exception:
                unknown = True
            if unknown:
                dims.discard(dimension)
    return True, dims


def resolve_capabilities(*, catalog: MetricCatalog, database_path: Path, identity: Identity) -> tuple[MetricCapability, ...]:
    allowed = "run_analysis" in identity.capabilities and bool(identity.data_scopes)
    states: dict[str, tuple[bool, set[str]]] = {}
    subject_columns: dict[str, set[str]] = {}
    order_ready = False
    if allowed:
        conn = None
        try:
            conn = _open_probe(database_path)
            drift = verify_published_views(conn)
            scope_column = str(getattr(catalog, "scope_column", "region_code") or "region_code")
            groups, scope_denied = resolve_scope_conditions(
                catalog.scope_rules, identity.data_scopes, default_column=scope_column
            )
            mapped_regions = {
                value for group in groups for column, values in group
                if column == "region_code" for value in values
            } if catalog.scope_rules else None
            for subject in ("cash", "inventory"):
                view = "dm_cash" if subject == "cash" else "dm_inventory"
                try:
                    if scope_denied:
                        states[subject] = (False, set())
                        continue
                    states[subject] = _subject_state(
                        conn, subject, identity, drift, scope_column, mapped_regions
                    )
                    subject_columns[subject] = _columns(conn, view)
                    if any(column not in subject_columns[subject] for group in groups for column, _ in group):
                        states[subject] = (False, set())
                except Exception:
                    states[subject] = (False, set())
            if states.get("cash", (False, set()))[0] and "source_ref" in _columns(conn, "dm_cash"):
                order_ready = not conn.execute("SELECT 1 FROM dm_cash WHERE event_type='payment' AND (source_ref IS NULL OR trim(source_ref)='') LIMIT 1").fetchone()
        except Exception:
            states = {}
        finally:
            if conn is not None:
                conn.close()
    out = []
    for mid, metric in catalog.metrics.items():
        subject = metric.computation.subject if metric.computation else "cash" if mid in _CASH else "inventory"
        ready, dims = states.get(subject, (False, set()))
        dims = set(dims)
        if ready:
            cols = subject_columns.get(subject, set())
            dims.update(name for name, meta in catalog.dimensions.items() if isinstance(meta, dict) and meta.get("column") in cols)
        supported = _computable(mid, catalog)
        reason = None
        if not allowed:
            reason = "无权查询"
        elif not supported:
            reason = "缺少已验证的数据与计算依据"
        elif not ready:
            reason = "数据契约尚未就绪"
        elif mid in {"M04", "M06"} and not order_ready:
            reason = "缺少可靠的支付订单引用"
        out.append(MetricCapability(mid, reason is None, tuple(d for d in metric.dimensions if d in dims) if reason is None else (), reason))
    return tuple(out)


def require_metrics_available(metric_ids: tuple[str, ...], *, capabilities: tuple[MetricCapability, ...]) -> None:
    from .query_spec import UnsupportedMetric, ValidationException
    by_id = {c.metric_id: c for c in capabilities}
    for mid in metric_ids:
        if mid not in by_id:
            raise UnsupportedMetric(f"未知指标: {mid}")
        if not by_id[mid].available:
            raise ValidationException("METRIC_UNAVAILABLE", f"指标暂不可用: {mid}（{by_id[mid].reason}）")


def check_query_capabilities(
    spec: QuerySpec, ctx: RequestContext, database_path: Path, catalog: MetricCatalog,
) -> tuple[MetricCapability, ...]:
    """Check requested metrics and dimensions before execution or a cache read."""
    from .query_spec import UnsupportedDimension
    capabilities = resolve_capabilities(catalog=catalog, database_path=database_path, identity=ctx.identity)
    require_metrics_available(tuple(spec.metric_ids), capabilities=capabilities)
    requested = set(spec.group_by) | {f.field for f in spec.filters if f.field in set(catalog.dimensions) | {"region", "branch", "store", "channel", "sku", "customer", "location"}}
    for cap in capabilities:
        if cap.metric_id in spec.metric_ids and requested - set(cap.dimensions):
            raise UnsupportedDimension("该指标不支持所选分析维度")
    return capabilities
