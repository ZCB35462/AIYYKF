"""M1-S03: 两张 DM 的结构化受控计划 —— 编译只认识 DM，模型不写 SQL。

为什么是「计划」而不是 SQL（计划 20 Task S03）：

模型/业务只能提出**受控意图**（指标、公共维度、期间、等值筛选）；
本模块把它变成 ControlledPlan：每张 DM 视图一条参数化只读 SQL，
分别聚合，绝不 JOIN 出宽表（一付多退会放大金额）。派生净额（M03）
只能由 reconcile.py 在分别聚合后相减 —— **模型不算净额**。

受控边界（Global Constraints）：

* 只接受语义注册里**已发布且授权**的指标/字段/算子/维度
  （semantic_registry.lookup）；未注册/无权/未发布 → 明确拒绝，
  且拒绝消息不披露视图/来源存在性；
* 算子白名单：sum / count / distinct_by_key / derived_subtract / derived_divide（库存时点余额等
  一律拒绝 —— 不支持的组合不猜）；
* 编译产物逐条过 D0 DM AST 白名单（guard_chatbi_compiled），
  只落在 dm_cash / dm_refund_daily；
* 权限范围强制进 SQL（按模型配置的 scope 字段 IN ...），不靠调用方自觉。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

from .catalog import ACTIVE_SCOPE_COLUMN, ACTIVE_SCOPE_RULES, ScopeGroups, resolve_scope_conditions, scope_predicate
from .compiler import CompileError, CompiledQuery
from .reconcile import SideResult

__all__ = [
    "PlanError",
    "ViewQuery",
    "DerivedStep",
    "ControlledPlan",
    "build_plan",
    "compile_plan",
    "execute_plan",
]

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DM_VIEWS = ("dm_cash", "dm_cash_daily", "dm_inventory")


def _aggregate_route(
    model: Any,
    metric_id: str,
    source_view: str,
    dims: Sequence[str],
    filters: Sequence[str],
) -> dict[str, str] | None:
    """Resolve a declared aggregate route; metadata decides, not metric ids."""
    requested = set(dims) | set(filters)
    for view, raw in (getattr(model, "aggregates", None) or {}).items():
        if str(raw.get("source_view")) != source_view:
            continue
        metrics = raw.get("metrics") or {}
        definition = metrics.get(metric_id)
        if not isinstance(definition, dict):
            continue
        if not requested <= set(raw.get("dimensions") or ()):
            continue
        column = str(definition.get("column") or "")
        operator = str(definition.get("operator") or "")
        if not column or operator not in {"sum", "count"}:
            continue
        return {
            "view": str(view),
            "column": column,
            "agg_sql": f"{operator.upper()}({column})",
        }
    return None


class PlanError(ValueError):
    """受控计划拒绝 —— 失败关闭；消息不披露未授权来源的存在性。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ViewQuery:
    """一张 DM 视图上一个指标的受控聚合（分别聚合的最小单元）。"""

    view: str
    metric_id: str
    source_column: str
    dimensions: tuple[tuple[str, str], ...]  # (维度名, 列名)
    filters: tuple[tuple[str, str], ...]  # (列名, 等值参数值)
    period: tuple[str, str]  # (start, end) 左闭右开
    # 计划 25 R2：查询时聚合表达式（来自指标目录 computation，注册时渲染）。
    agg_sql: str = ""
    # 计划 25 R3：当前口径版本（随行返回）。
    caliber_version: str = ""
    # 计划 25 R2：结构化排除 WHERE 片段（空串 = 不排除）。
    excludes_where: str = ""
    # 聚合表不可用时回退到行级宽视图；空串 = 无回退。
    fallback_view: str = ""
    fallback_agg_sql: str = ""
    fallback_excludes_where: str = ""


@dataclass(frozen=True)
class DerivedStep:
    """派生步骤：只允许 M03 减法与 M06 除法两个固定安全公式。"""

    metric_id: str
    operator: str
    bases: tuple[str, ...]


@dataclass(frozen=True)
class ControlledPlan:
    """结构化受控计划 —— compile(plan) 产出各视图参数化只读 SQL。"""

    model_hash: str
    view_queries: tuple[ViewQuery, ...]
    align_dimensions: tuple[str, ...]
    derived_steps: tuple[DerivedStep, ...]
    permissions: tuple[str, ...]
    period: dict[str, str]
    version_fingerprint: str
    scope_groups: ScopeGroups | None = None
    scope_denied: bool = False
    source_routes: tuple[dict[str, str], ...] = ()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _ident(name: str) -> str:
    if not _IDENT_RE.match(str(name)):
        raise CompileError("BAD_IDENTIFIER", f"非法标识符: {name}")
    return str(name)


def _model_hash(model: Any) -> str:
    payload = {
        "id": model.id,
        "revision": model.revision,
        "bindings": sorted(
            (mid, b.operator, b.source_view, b.source_column, b.caliber_version, b.agg_sql)
            for mid, b in model.metric_bindings.items()
        ),
        "dimensions": sorted((d.name, d.column) for d in model.dimensions.values()),
    }
    return _sha(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str))


def _version_fingerprint(
    model: Any,
    used: Sequence[str],
    scope_groups: ScopeGroups | None = None,
    scope_denied: bool = False,
) -> str:
    from ..data.dm_views import published_view_fingerprints

    payload = {
        "model": _model_hash(model),
        "chains": sorted(
            (mid, list(model.metric_bindings[mid].caliber_chain))
            for mid in used
            if mid in model.metric_bindings
        ),
        "views": sorted(published_view_fingerprints().items()),
        "scope": {"denied": scope_denied, "groups": scope_groups or ()},
    }
    return _sha(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str))


def _refusal_for(metric_id: str, catalog: Any) -> tuple[str, str]:
    """目录已知但未注册安全来源 —— 按指标家族给**明确**拒绝理由。

    理由来自指标元数据（dedup/grain/公式），不是按 ID 硬编码；
    未注册不等于不存在的问题 —— 拒绝消息不披露 DM 视图/来源。
    """
    metric = catalog.metrics.get(metric_id)
    if metric is None:
        return "CAPABILITY_NOT_PROVIDED", "该能力未提供（指标不在已注册语义模型内）"
    if getattr(metric, "dedup", False) or "去重" in str(metric.formula):
        return (
            "UNSUPPORTED_COMBINATION",
            f"{metric_id}（{metric.name}）是去重类指标：去重计数不能跨组相加，"
            "未注册安全来源 —— 拒绝（不猜汇总口径）",
        )
    if getattr(metric, "grain", "") == "snapshot" or getattr(metric, "time_axis", "") == "as_of":
        return (
            "UNSUPPORTED_COMBINATION",
            f"{metric_id}（{metric.name}）是库存时点余额：不能跨日求和，"
            "需单独能力声明 —— 拒绝（时点值不是流量）",
        )
    formula = str(getattr(metric, "formula", "") or "")
    if "分母" in formula or "除以" in formula or "/" in formula:
        return (
            "UNSUPPORTED_COMBINATION",
            f"{metric_id}（{metric.name}）是比率类指标：分母可能为零、比率不可跨组加和，"
            "未注册安全来源 —— 拒绝",
        )
    return (
        "UNSUPPORTED_COMBINATION",
        f"{metric_id} 未注册安全来源（语义模型只登记可安全查询的指标）—— 拒绝",
    )


def build_plan(
    model: Any,
    *,
    metric_ids: Sequence[str],
    period: Mapping[str, str],
    ctx: Any,
    release: Any,
    dimensions: Sequence[str] = (),
    filters: Mapping[str, str] | None = None,
) -> ControlledPlan:
    """业务意图 → 受控计划。任何一项不合法都明确拒绝。"""
    # —— 发布与授权（先于任何指标解析 —— 不泄漏存在性）——
    if release is None or getattr(release, "state", None) != "active":
        raise PlanError(
            "NOT_PUBLISHED", "当前没有活动发布包 —— 受控计划只绑定已发布资产"
        )
    identity = getattr(ctx, "identity", None)
    caps = frozenset(getattr(identity, "capabilities", ()) or ())
    scopes = frozenset(getattr(identity, "data_scopes", ()) or ())
    if "run_analysis" not in caps or not scopes:
        raise PlanError(
            "UNAUTHORIZED",
            "缺少分析能力或数据范围 —— 受控计划拒绝（不披露来源是否存在）",
        )

    # —— 期间：左闭右开 ——
    try:
        start = date.fromisoformat(str(period.get("start"))[:10])
        end = date.fromisoformat(str(period.get("end"))[:10])
    except (TypeError, ValueError) as exc:
        raise PlanError("INVALID_PERIOD", f"期间不合法: {exc}") from exc
    if not start < end:
        raise PlanError("INVALID_PERIOD", "期间必须左闭右开且 start < end")

    # —— 公共维度：显式、不重复（名字与列都不许重复映射）——
    dims = tuple(str(d) for d in dimensions)
    if len(set(dims)) != len(dims):
        raise PlanError("DUPLICATE_DIMENSION", f"对齐维度重复: {dims}")
    filter_names = tuple(str(k) for k in (filters or {}))
    if len(set(filter_names)) != len(filter_names):
        raise PlanError("DUPLICATE_DIMENSION", "筛选维度重复")
    dim_columns: list[tuple[str, str]] = []
    seen_columns: set[str] = set()
    for name in dims:
        dim = model.dimensions.get(name)
        if dim is None:
            raise PlanError("UNSUPPORTED_DIMENSION", f"维度 {name} 不在语义注册内")
        if dim.column in seen_columns:
            raise PlanError(
                "DUPLICATE_DIMENSION",
                f"维度 {name} 与已选维度映射到同一列 {dim.column} —— 重复映射拒绝",
            )
        seen_columns.add(dim.column)
        dim_columns.append((name, dim.column))
    for name in filter_names:
        if name not in model.dimensions:
            raise PlanError("UNSUPPORTED_DIMENSION", f"筛选维度 {name} 不在语义注册内")
    filter_items = tuple(
        (model.dimensions[name].column, str((filters or {})[name]))
        for name in filter_names
    )

    # —— 指标：逐个经 lookup（已发布 + 授权 + 已注册）——
    from ..core.assets import catalog_path
    from .catalog import load_catalog

    catalog = load_catalog(catalog_path())
    derived_steps: list[DerivedStep] = []
    base_ids: list[str] = []
    for mid in [str(m) for m in metric_ids]:
        binding = model.lookup(mid, ctx, release)
        if binding is None:
            raise PlanError(*_refusal_for(mid, catalog))
        if binding.operator in {"derived_subtract", "derived_divide"}:
            bases = tuple(str(b) for b in binding.bases)
            if len(bases) != 2:
                raise PlanError(
                    "UNSUPPORTED_COMBINATION",
                    f"{mid} 的派生基础不合法（只支持两个基础）",
                )
            if binding.operator == "derived_subtract" and (mid != "M03" or bases != ("M01", "M02")):
                raise PlanError("UNSUPPORTED_COMBINATION", "derived_subtract 只允许 M03 = M01 - M02")
            if binding.operator == "derived_divide" and (mid != "M06" or bases != ("M01", "M04")):
                raise PlanError("UNSUPPORTED_COMBINATION", "derived_divide 只允许 M06 = M01 / M04")
            derived_steps.append(DerivedStep(metric_id=mid, operator=binding.operator, bases=bases))
            for base in bases:
                if model.lookup(base, ctx, release) is None:
                    raise PlanError(*_refusal_for(base, catalog))
                base_ids.append(base)
        elif binding.operator in {"sum", "count", "count_distinct", "distinct_by_key"}:
            base_ids.append(mid)
        else:
            raise PlanError(
                "UNSUPPORTED_COMBINATION",
                f"{mid} 的算子 {binding.operator} 不在受控计划实现内 —— 拒绝",
            )

    # 维度必须被每个参与绑定支持
    for mid in list(dict.fromkeys(base_ids)):
        binding = model.metric_bindings[mid]
        for name in dims:
            if name not in binding.supported_dimensions:
                raise PlanError(
                    "UNSUPPORTED_DIMENSION",
                    f"维度 {name} 不被 {mid} 支持 —— 不支持的组合拒绝",
                )

    # —— 每个 (视图, 指标) 一条参数化聚合 ——
    view_queries: list[ViewQuery] = []
    for mid in dict.fromkeys(base_ids):
        binding = model.metric_bindings[mid]
        if binding.operator not in {"sum", "count", "count_distinct", "distinct_by_key"} or not binding.source_view or not binding.source_column:
            raise PlanError(
                "UNSUPPORTED_COMBINATION", f"{mid} 缺少可聚合的安全来源绑定"
            )
        if not binding.agg_sql:
            raise PlanError(
                "UNSUPPORTED_COMBINATION", f"{mid} 缺少查询时聚合定义（目录 computation）"
            )
        if binding.source_view not in _DM_VIEWS:
            raise PlanError(
                "NON_DM_SOURCE", f"{mid} 的来源不是已发布 DM 视图 —— 拒绝"
            )
        aggregate = _aggregate_route(
            model, mid, binding.source_view, dims, filter_names
        )
        use_aggregate = aggregate is not None
        source_view = aggregate["view"] if aggregate else binding.source_view
        source_column = aggregate["column"] if aggregate else binding.source_column
        agg_sql = aggregate["agg_sql"] if aggregate else binding.agg_sql
        view_queries.append(
            ViewQuery(
                view=source_view,
                metric_id=mid,
                source_column=source_column,
                dimensions=tuple(dim_columns),
                filters=filter_items,
                period=(start.isoformat(), end.isoformat()),
                agg_sql=agg_sql,
                caliber_version=binding.caliber_version,
                # The aggregate is rebuilt with the metric exclusion already
                # applied; source_ref is intentionally absent from that view.
                excludes_where="" if use_aggregate else binding.excludes_where,
                fallback_view=binding.source_view if use_aggregate else "",
                fallback_agg_sql=binding.agg_sql if use_aggregate else "",
                fallback_excludes_where=binding.excludes_where if use_aggregate else "",
            )
        )

    used = tuple(dict.fromkeys([*base_ids, *(s.metric_id for s in derived_steps)]))
    scope_groups, scope_denied = resolve_scope_conditions(
        ACTIVE_SCOPE_RULES.get(), scopes, default_column=ACTIVE_SCOPE_COLUMN.get()
    )
    return ControlledPlan(
        model_hash=_model_hash(model),
        view_queries=tuple(view_queries),
        align_dimensions=dims,
        derived_steps=tuple(derived_steps),
        permissions=tuple(sorted(scopes)),
        period={"start": start.isoformat(), "end": end.isoformat(),
                "tz": str(period.get("tz") or "Asia/Shanghai")},
        version_fingerprint=_version_fingerprint(
            model, used, scope_groups, scope_denied
        ),
        scope_groups=scope_groups,
        scope_denied=scope_denied,
        source_routes=tuple(
            {
                "metric_id": vq.metric_id,
                "view": vq.view,
                "fallback_view": vq.fallback_view,
            }
            for vq in view_queries
        ),
    )


def _compile_view_query(
    vq: ViewQuery, plan: ControlledPlan, *, fallback: bool = False
) -> CompiledQuery:
    view = vq.fallback_view if fallback else vq.view
    agg_sql = vq.fallback_agg_sql if fallback else vq.agg_sql
    excludes_where = vq.fallback_excludes_where if fallback else vq.excludes_where
    selects = [f"{_ident(col)} AS {_ident(name)}" for name, col in vq.dimensions]
    selects.append(":cv AS caliber_version")
    selects.append(f"{agg_sql} AS value")
    where = [
        "business_date >= :period_start",
        "business_date < :period_end",
    ]
    if excludes_where:
        where.append(f"({excludes_where})")
    params: dict[str, Any] = {
        "cv": vq.caliber_version,
        "period_start": vq.period[0],
        "period_end": vq.period[1],
    }
    for i, (col, value) in enumerate(vq.filters):
        where.append(f"{_ident(col)} = :f{i}")
        params[f"f{i}"] = value
    if plan.scope_groups is None:
        scope_conditions, scope_denied = resolve_scope_conditions(
            ACTIVE_SCOPE_RULES.get(), plan.permissions,
            default_column=ACTIVE_SCOPE_COLUMN.get(),
        )
    else:
        scope_conditions, scope_denied = plan.scope_groups, plan.scope_denied
    scope_where = scope_predicate(scope_conditions, scope_denied, params, prefix="perm")
    if scope_where:
        where.append(scope_where)
    group = [col for _name, col in vq.dimensions]
    group_sql = f" GROUP BY {', '.join(group)}" if group else ""
    sql = (
        f"SELECT {', '.join(selects)} FROM {_ident(view)} "
        f"WHERE {' AND '.join(where)}{group_sql}"
    )
    return CompiledQuery(
        sql=sql,
        params=params,
        allowed_tables=(view,),
        query_hash=_sha(sql + json.dumps(params, sort_keys=True, default=str)),
        metric_ids=(vq.metric_id,),
        kind="cash",
        group_by=tuple(name for name, _ in vq.dimensions),
        layer="dm",
    )


def compile_plan(plan: ControlledPlan) -> tuple[CompiledQuery, ...]:
    """计划 → 各视图参数化只读 SQL（调用方执行前仍过 D0 DM AST 白名单）。"""
    # 派生步骤同样受控：算子白名单 + 基础必须真的被各视图聚合覆盖。
    # 只允许 M03 减法与 M06 除法；其他组合到不了执行 —— 编译即拒绝。
    covered = {vq.metric_id for vq in plan.view_queries}
    for step in plan.derived_steps:
        if step.operator not in {"derived_subtract", "derived_divide"}:
            raise CompileError(
                "UNSUPPORTED_OPERATOR",
                f"派生算子 {step.operator} 不在白名单（derived_subtract/derived_divide）—— 拒绝",
            )
        if step.operator == "derived_subtract" and (step.metric_id != "M03" or step.bases != ("M01", "M02")):
            raise CompileError("UNSUPPORTED_OPERATOR", "derived_subtract 只允许 M03 = M01 - M02")
        if step.operator == "derived_divide" and (step.metric_id != "M06" or step.bases != ("M01", "M04")):
            raise CompileError("UNSUPPORTED_OPERATOR", "derived_divide 只允许 M06 = M01 / M04")
        if len(step.bases) != 2 or not set(step.bases) <= covered:
            raise CompileError(
                "UNSUPPORTED_OPERATOR",
                f"派生 {step.metric_id} 的基础 {step.bases} 未被视图聚合覆盖 —— 拒绝",
            )
    return tuple(_compile_view_query(vq, plan) for vq in plan.view_queries)


def _fetch_side(conn: sqlite3.Connection, compiled: CompiledQuery) -> list[dict[str, Any]]:
    cur = conn.execute(compiled.sql, dict(compiled.params))
    cols = [d[0] for d in cur.description or []]
    return [{cols[i]: row[i] for i in range(len(cols))} for row in cur.fetchall()]


def execute_plan(
    plan: ControlledPlan,
    queries: Sequence[CompiledQuery],
    *,
    database_path: Path | str,
) -> tuple[SideResult, ...]:
    """逐视图只读执行 —— 单侧失败显式保留，不当 0。"""
    from .executor import ExecutionError, _manifest_evidence, _open_readonly
    from .sql_guard import guard_chatbi_compiled

    conn = _open_readonly(Path(database_path))
    try:
        watermark = _manifest_evidence(conn).get("data_cutoff")
        by_metric = {vq.metric_id: vq for vq in plan.view_queries}
        stale_aggregates = _stale_aggregate_metrics(conn, plan)
        sides: list[SideResult] = []
        for compiled in queries:
            mid = compiled.metric_ids[0]
            view = compiled.allowed_tables[0]
            if mid in stale_aggregates:
                fallback = _try_fallback(conn, plan, by_metric.get(mid), watermark)
                if fallback is not None:
                    sides.append(fallback)
                    continue
            try:
                guard_chatbi_compiled(compiled.sql, compiled.params, compiled.allowed_tables)
                rows = _fetch_side(conn, compiled)
                sides.append(
                    SideResult(
                        view=view,
                        metric_id=mid,
                        rows=tuple(rows),
                        watermark=watermark,
                    )
                )
            except ExecutionError as exc:
                fallback = _try_fallback(conn, plan, by_metric.get(mid), watermark)
                if fallback is not None:
                    sides.append(fallback)
                    continue
                sides.append(
                    SideResult(
                        view=view,
                        metric_id=mid,
                        status="failed",
                        error_code=exc.code,
                        watermark=watermark,
                    )
                )
            except sqlite3.Error:
                fallback = _try_fallback(conn, plan, by_metric.get(mid), watermark)
                if fallback is not None:
                    sides.append(fallback)
                    continue
                sides.append(
                    SideResult(
                        view=view,
                        metric_id=mid,
                        status="failed",
                        error_code="SOURCE_ERROR",
                        watermark=watermark,
                    )
                )
        return tuple(sides)
    finally:
        conn.close()


def _stale_aggregate_metrics(conn, plan: ControlledPlan) -> set[str]:
    """Aggregate routes must not serve a coarser watermark than the wide table."""
    stale: set[str] = set()
    for vq in plan.view_queries:
        if not vq.fallback_view or vq.view == vq.fallback_view:
            continue
        try:
            aggregate_max = conn.execute(
                f"SELECT MAX(business_date) FROM {_ident(vq.view)}"
            ).fetchone()[0]
            wide_max = conn.execute(
                f"SELECT MAX(business_date) FROM {_ident(vq.fallback_view)}"
            ).fetchone()[0]
        except sqlite3.Error:
            stale.add(vq.metric_id)
            continue
        if wide_max is not None and (
            aggregate_max is None or str(aggregate_max) < str(wide_max)
        ):
            stale.add(vq.metric_id)
    return stale


def _try_fallback(
    conn,
    plan: ControlledPlan,
    vq: ViewQuery | None,
    watermark: str | None,
) -> SideResult | None:
    if vq is None or not vq.fallback_view:
        return None
    from .sql_guard import guard_chatbi_compiled

    fallback = _compile_view_query(vq, plan, fallback=True)
    try:
        guard_chatbi_compiled(fallback.sql, fallback.params, fallback.allowed_tables)
        rows = _fetch_side(conn, fallback)
    except Exception:
        return None
    return SideResult(
        view=fallback.allowed_tables[0],
        metric_id=vq.metric_id,
        rows=tuple(rows),
        watermark=watermark,
    )


def source_routes(
    plan: ControlledPlan,
    sides: Sequence[SideResult],
) -> tuple[dict[str, str], ...]:
    """Report which source each metric actually used, without mutating the plan."""
    used = {side.metric_id: side for side in sides}
    routes: list[dict[str, str]] = []
    for route in plan.source_routes:
        metric_id = route["metric_id"]
        side = used.get(metric_id)
        if side is None:
            routes.append({**route, "status": "not_run", "fallback_used": "false"})
            continue
        fallback = bool(route.get("fallback_view")) and side.view != route.get("view")
        routes.append({
            **route,
            "view": side.view,
            "status": "failed" if side.status == "failed" else (
                "fallback" if fallback else "hit"
            ),
            "fallback_used": "true" if fallback else "false",
        })
    return tuple(routes)
