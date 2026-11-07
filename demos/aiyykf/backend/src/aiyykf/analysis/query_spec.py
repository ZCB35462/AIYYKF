"""QuerySpec v1 + semantic validation (T05)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..core.contracts import RequestContext
from .catalog import MetricCatalog, load_catalog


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
    catalog_version: str
    grain: str
    time_axis: str


def _default_catalog() -> MetricCatalog:
    default_path = (
        Path(__file__).resolve().parents[4] / "assets" / "catalogs" / "metrics-v1.yaml"
    )
    return load_catalog(default_path)


def validate_spec(
    spec: QuerySpec,
    ctx: RequestContext,
    catalog: MetricCatalog | None = None,
) -> ValidatedSpec:
    if catalog is None:
        catalog = _default_catalog()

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
        if f.op in ("eq", "in") and f.field not in KNOWN_DIMENSIONS:
            raise UnsupportedDimension(f"未知过滤字段: {f.field}")

    for o in spec.order_by:
        if o.direction not in ("asc", "desc"):
            raise ValidationException("BAD_ORDER", f"不支持排序方向: {o.direction}")

    if spec.limit <= 0 or spec.limit > 500:
        raise ValidationException("BAD_LIMIT", "limit 必须在 1..500")

    scope = tuple(sorted(ctx.identity.data_scopes))
    period_dict = spec.period.model_dump() if spec.period else None
    return ValidatedSpec(
        metric_ids=tuple(spec.metric_ids),
        period=period_dict,
        as_of=spec.as_of,
        group_by=tuple(spec.group_by),
        filters=tuple(f.model_dump() for f in spec.filters),
        order_by=tuple(o.model_dump() for o in spec.order_by),
        limit=spec.limit,
        scope_data=scope,
        catalog_version=catalog.version,
        grain=next(iter(grains)) if grains else "transaction",
        time_axis=next(iter(axes)) if axes else "payment",
    )
