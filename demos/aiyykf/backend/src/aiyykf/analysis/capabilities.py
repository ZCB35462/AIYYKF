"""Dataset-bound product capabilities; definitions alone are not executable."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.identity import Identity
from ..data.dm_views import verify_published_views
from .catalog import MetricCatalog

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


def _computable(mid: str, catalog: MetricCatalog, seen: frozenset[str] = frozenset()) -> bool:
    if mid in seen or mid not in catalog.metrics:
        return False
    definition = catalog.get(mid)
    if mid in {"M03", "M06"}:
        from .compiler import DERIVED_METRICS
        bases = DERIVED_METRICS[mid]
        return tuple(definition.derived_from) == bases and all(_computable(base, catalog, seen | {mid}) for base in bases)
    comp = definition.computation
    return (comp is not None and comp.kind in {"sum", "count_distinct"}
            and comp.subject == ("cash" if mid in _CASH else "inventory")
            and comp.measure in ({"amount_cent", "source_ref"} if mid in _CASH else {"qty"}))


def _subject_state(conn: sqlite3.Connection, subject: str, identity: Identity, drift: dict[str, str]) -> tuple[bool, set[str]]:
    view = "dm_cash" if subject == "cash" else "dm_inventory"
    columns = {r[1] for r in conn.execute(f"PRAGMA table_info({view})")}
    dimmap = _CASH_DIMS if subject == "cash" else _INV_DIMS
    dims = {d for d, col in dimmap.items() if col in columns}
    required = ({"event_type", "amount_cent", "source_ref", "region_code", "attributed_date"} if subject == "cash" else {"event_type", "qty", "sku_id", "location_id", "region_code", "business_date"})
    if view in drift or not required <= columns:
        return False, dims
    global_scope = bool({"CN-ALL", "*"} & set(identity.data_scopes))
    regions = {row[0] for row in conn.execute("SELECT region_code FROM dim_region")}
    if not global_scope and not regions.intersection(identity.data_scopes):
        return False, dims
    if conn.execute(f"SELECT 1 FROM {view} v LEFT JOIN dim_region d ON v.region_code=d.region_code WHERE d.region_code IS NULL AND NOT (v.region_code='CN-ALL' AND ?) LIMIT 1", (global_scope,)).fetchone():
        return False, dims
    if subject == "inventory":
        loccols = {r[1] for r in conn.execute("PRAGMA table_info(dim_location)")}
        if not {"location_code", "region_code"} <= loccols:
            return False, dims
        if conn.execute("SELECT 1 FROM dm_inventory v LEFT JOIN dim_location d ON v.location_id=d.location_code LEFT JOIN dim_sku s ON v.sku_id=s.sku_code WHERE d.location_code IS NULL OR v.region_code != d.region_code OR s.sku_code IS NULL LIMIT 1").fetchone():
            return False, dims
    else:
        for dimension, table, column in (("branch", "dim_branch", "branch_code"), ("store", "dim_store", "store_code")):
            try:
                unknown = conn.execute(
                    f"SELECT 1 FROM dm_cash v LEFT JOIN {table} d ON v.{column}=d.{column} "
                    f"WHERE d.{column} IS NULL LIMIT 1"
                ).fetchone()
            except sqlite3.Error:
                unknown = True
            if unknown:
                dims.discard(dimension)
    return True, dims


def resolve_capabilities(*, catalog: MetricCatalog, database_path: Path, identity: Identity) -> tuple[MetricCapability, ...]:
    allowed = "run_analysis" in identity.capabilities and bool(identity.data_scopes)
    states: dict[str, tuple[bool, set[str]]] = {}
    order_ready = False
    if allowed:
        try:
            with closing(sqlite3.connect(Path(database_path).resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                drift = verify_published_views(conn)
                for subject in ("cash", "inventory"):
                    try:
                        states[subject] = _subject_state(conn, subject, identity, drift)
                    except sqlite3.Error:
                        states[subject] = (False, set())
                if states.get("cash", (False, set()))[0]:
                    order_ready = not conn.execute("SELECT 1 FROM dm_cash WHERE event_type='payment' AND (source_ref IS NULL OR trim(source_ref)='') LIMIT 1").fetchone()
        except (sqlite3.Error, OSError, ValueError):
            states = {}
    out = []
    for mid, metric in catalog.metrics.items():
        ready, dims = states.get("cash" if mid in _CASH else "inventory", (False, set()))
        supported = (mid in _CASH or mid in _FLOW) and _computable(mid, catalog)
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
    requested = set(spec.group_by) | {f.field for f in spec.filters if f.field in {"region", "branch", "store", "channel", "sku", "customer", "location"}}
    for cap in capabilities:
        if cap.metric_id in spec.metric_ids and requested - set(cap.dimensions):
            raise UnsupportedDimension("该指标不支持所选分析维度")
    return capabilities
