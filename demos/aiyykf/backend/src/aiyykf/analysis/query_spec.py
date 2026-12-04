"""QuerySpec v1 + semantic validation (T05)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..core.contracts import RequestContext
from .catalog import (
    MetricCatalog,
    ScopeGroups,
    load_catalog,
    render_aggregation,
    render_excludes,
    resolve_scope_conditions,
)

# LLM 常见的 SQL 风格操作符别名 -> 内部规范操作符
# 只归一化到编译器真正支持的操作符（eq/in/gte/lte/gt/lt），避免下游无法编译
_OP_ALIASES = {
    "=": "eq",
    "==": "eq",
    "eq": "eq",
    "in": "in",
    ">=": "gte",
    "<=": "lte",
    ">": "gt",
    "<": "lt",
}

# Range ops only allowed on these columns
RANGE_FIELDS = {
    "pay_time",
    "refund_time",
    "occurred_at",
    "amount_cent",
    "qty",
}

KNOWN_DIMENSIONS = {
    "region",
    "store",
    "channel",
    "customer",
    "sku",
    "supplier",
    "location",
    "inventory_status",
    "aftersale_type",
    "status",
    "reason",
    "source_location",
    "target_location",
}


class Period(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str
    end: str
    tz: str = "Asia/Shanghai"


class Filter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    op: str
    value: Any

    @field_validator("op", mode="before")
    @classmethod
    def _normalize_op(cls, v: Any) -> Any:
        """归一化模型输出的操作符写法。

        LLM 常输出 SQL 风格的 "=" / "!=" / ">=" 而不是 "eq" / "in"。
        服务端必须容错——模型输出不可控，边界收敛在入口这一层。
        """
        if not isinstance(v, str):
            return v
        key = v.strip().lower()
        return _OP_ALIASES.get(key, v)


class OrderBy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    direction: str = "asc"


class QuerySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_ids: list[str]
    period: Period | None = None
    as_of: str | None = None
    group_by: list[str] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    order_by: list[OrderBy] = Field(default_factory=list)
    limit: int = 20


class ValidationException(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class UnsupportedDimension(ValidationException):
    def __init__(self, message: str) -> None:
        super().__init__("UNSUPPORTED_DIMENSION", message)


class UnsupportedMetric(ValidationException):
    def __init__(self, message: str) -> None:
        super().__init__("UNSUPPORTED_METRIC", message)


@dataclass(frozen=True)
class ValidatedSpec:
    metric_ids: tuple[str, ...]
    period: dict[str, Any] | None
    as_of: str | None
    group_by: tuple[str, ...]
    filters: tuple[dict[str, Any], ...]
    order_by: tuple[dict[str, Any], ...]
    limit: int
    scope_data: tuple[str, ...]
    scope_column: str
    catalog_version: str
    grain: str
    time_axis: str
    # T32: 本次查询实际生效的口径版本（metric_id -> semver）。
    # 计划 25 R3：只按当前版出数 —— 恒为目录的最新版本。
    metric_versions: tuple[tuple[str, str], ...] = ()
    # 计划 25 R2：查询时聚合（metric_id, 视图, 聚合表达式, 排除 WHERE 片段）。
    # 由指标目录的 computation/excludes 渲染而来 —— 口径的可执行形态。
    aggregations: tuple[tuple[str, str, str, str], ...] = ()
    dimension_columns: tuple[tuple[str, str], ...] = ()
    scope_conditions: ScopeGroups = ()
    scope_denied: bool = False


def _default_catalog() -> MetricCatalog:
    from ..core.assets import catalog_path

    return load_catalog(catalog_path())


def _month_last_day(d: date) -> date:
    """返回 d 所在自然月的最后一天（闰年 2 月 = 29 号）。"""
    first_next = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first_next - timedelta(days=1)


def _normalize_month_period(spec: QuerySpec) -> None:
    """修正"查整月但 end 写成当月最后一天"的期间。

    period 是左闭右开 [start, end)。模型常把"2 月"写成
    start=2026-02-01, end=2026-02-28 —— 这会让 2/28 当天被排除，
    取数静默少一天。system prompt 已说明约定，这里做兜底自愈。

    只在 end 恰好是"start 所在月的最后一天"时才修正：
    这个形状唯一对应"查整月"语义，不会误伤真正的月末窗口。
    """
    period = spec.period
    if period is None:
        return
    try:
        start = date.fromisoformat(period.start)
        end = date.fromisoformat(period.end)
    except ValueError:
        return
    # start 必须是该月 1 号，否则不是"整月"语义
    if start.day != 1:
        return
    # end 必须恰好是 start 所在月的最后一天（用日历推进，闰年 2 月取 29 号）
    last_day = _month_last_day(start)
    if end != last_day:
        return
    period.end = (last_day + timedelta(days=1)).isoformat()


def validate_spec(
    spec: QuerySpec,
    ctx: RequestContext,
    catalog: MetricCatalog | None = None,
) -> ValidatedSpec:
    if catalog is None:
        catalog = _default_catalog()

    _normalize_month_period(spec)

    # period / as_of mutex
    if spec.period is not None and spec.as_of is not None:
        raise ValidationException(
            "TIME_MUTEX", "period 与 as_of 互斥，只能提供其一"
        )
    if spec.period is None and spec.as_of is None:
        raise ValidationException("TIME_REQUIRED", "必须提供 period 或 as_of")

    grains: set[str] = set()
    axes: set[str] = set()
    for mid in spec.metric_ids:
        if mid not in catalog.metrics:
            raise UnsupportedMetric(f"未知指标: {mid}")
        m = catalog.get(mid)
        grains.add(m.grain)
        axes.add(m.time_axis)
        for dim in spec.group_by:
            if dim not in m.dimensions:
                raise UnsupportedDimension(
                    f"指标 {mid}({m.name}) 不支持维度 {dim}，可用: {list(m.dimensions)}"
                )

    if len(grains) > 1:
        raise ValidationException(
            "MIXED_GRAIN",
            f"transaction/snapshot 不能混查: {sorted(grains)}；请拆成多次查询",
        )

    # Snapshot metrics are point-in-time — period would compute net flow (I1).
    if "snapshot" in grains:
        if spec.as_of is None:
            raise ValidationException(
                "SNAPSHOT_REQUIRES_AS_OF",
                "时点指标（库存/可售/预留等）必须提供 as_of，不能用 period 累加",
            )

    for f in spec.filters:
        if f.op not in ("eq", "in", "gte", "lte", "gt", "lt"):
            raise ValidationException("UNSUPPORTED_OP", f"不支持的操作符: {f.op}")
        if f.op in ("gte", "lte", "gt", "lt") and f.field not in RANGE_FIELDS:
            raise ValidationException(
                "UNSUPPORTED_OP",
                f"范围条件仅允许日期/数值列，{f.field} 不支持 {f.op}",
            )
        if f.op in ("eq", "in") and f.field not in KNOWN_DIMENSIONS | set(catalog.dimensions):
            raise UnsupportedDimension(f"未知过滤字段: {f.field}")

    for o in spec.order_by:
        if o.direction not in ("asc", "desc"):
            raise ValidationException("BAD_ORDER", f"不支持排序方向: {o.direction}")

    if spec.limit <= 0 or spec.limit > 500:
        raise ValidationException("BAD_LIMIT", "limit 必须在 1..500")

    scope = tuple(sorted(ctx.identity.data_scopes))
    scope_conditions, scope_denied = resolve_scope_conditions(
        catalog.scope_rules, scope, default_column=catalog.scope_column
    )
    period_dict = spec.period.model_dump() if spec.period else None

    # —— T32：解析本次查询实际生效的口径版本 ——
    # 用期间起点（period）或 as_of 作为口径生效时点：
    # 查 2026-01 的数就用 1.0.0 的口径，查 2026-02 就用 2.0.0 的口径。
    # 查不到对应版本 -> CALIBER_NOT_YET_EFFECTIVE（越界拒绝，不静默用最新版）。
    metric_versions: list[tuple[str, str]] = []
    # 计划 25 R2：聚合闭包 —— 派生指标的基础指标也要带上聚合定义。
    needed: list[str] = list(spec.metric_ids)
    work = list(spec.metric_ids)
    while work:
        m = catalog.get(work.pop())
        for base in m.derived_from:
            if base not in needed:
                needed.append(base)
                work.append(base)
    aggregations: list[tuple[str, str, str, str]] = []
    for mid in needed:
        m = catalog.get(mid)
        comp = m.computation
        if comp is None or comp.kind == "snapshot_balance":
            continue
        view = "dm_cash" if comp.subject == "cash" else "dm_inventory"
        aggregations.append(
            (mid, view, render_aggregation(comp), render_excludes(m.excludes_rules))
        )
    for mid in spec.metric_ids:
        m = catalog.get(mid)
        metric_versions.append((mid, m.current_semver))

    return ValidatedSpec(
        metric_ids=tuple(spec.metric_ids),
        period=period_dict,
        as_of=spec.as_of,
        group_by=tuple(spec.group_by),
        filters=tuple(f.model_dump() for f in spec.filters),
        order_by=tuple(o.model_dump() for o in spec.order_by),
        limit=spec.limit,
        scope_data=scope,
        scope_column=catalog.scope_column,
        catalog_version=catalog.version,
        grain=next(iter(grains)) if grains else "transaction",
        time_axis=next(iter(axes)) if axes else "payment",
        metric_versions=tuple(metric_versions),
        aggregations=tuple(aggregations),
        dimension_columns=tuple((name, meta["column"]) for name, meta in catalog.dimensions.items()
                                if isinstance(meta, dict) and meta.get("column")),
        scope_conditions=scope_conditions,
        scope_denied=scope_denied,
    )
