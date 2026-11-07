"""Metrics catalog loader (T05)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class MetricDef:
    metric_id: str
    name: str
    grain: str  # transaction | snapshot
    time_axis: str
    unit: str
    formula: str
    dimensions: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    derived_from: tuple[str, ...] = ()
    dedup: bool = False
    state: str = "required"


@dataclass
class MetricCatalog:
    version: str
    timezone: str
    metrics: dict[str, MetricDef]
    dimensions: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def metric_ids(self) -> list[str]:
        return sorted(self.metrics.keys())

    def get(self, metric_id: str) -> MetricDef:
        return self.metrics[metric_id]

    def resolve_alias(self, text: str) -> str | None:
        for mid, m in self.metrics.items():
            if text in m.aliases or text == m.name:
                return mid
        return None


def load_catalog(path: Path | str) -> MetricCatalog:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    metrics: dict[str, MetricDef] = {}
    for mid, raw in (data.get("metrics") or {}).items():
        metrics[mid] = MetricDef(
            metric_id=mid,
            name=raw["name"],
            grain=raw["grain"],
            time_axis=raw["time_axis"],
            unit=raw["unit"],
            formula=raw.get("formula", ""),
            dimensions=tuple(raw.get("dimensions") or ()),
            aliases=tuple(raw.get("aliases") or ()),
            derived_from=tuple(raw.get("derived_from") or ()),
            dedup=bool(raw.get("dedup", False)),
            state=raw.get("state", "required"),
        )
    return MetricCatalog(
        version=data.get("version", "v1"),
        timezone=data.get("timezone", "Asia/Shanghai"),
        metrics=metrics,
        dimensions=data.get("dimensions") or {},
    )
