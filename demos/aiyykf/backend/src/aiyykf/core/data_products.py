"""数据产品卡（T42b）：AI 应用与数仓之间的契约。

Why this module exists
---------------------
After T40 the warehouse has four layers and after T41 every metric carries a
caliber card. But the data is still only consumed by AIYYKF itself. In real
life a finished warehouse serves *many* downstream consumers: BI dashboards,
data services, feature stores — and now AI applications.

The difference that matters:

- A BI dashboard is read by a **human**, who reads the caliber note and
  challenges the number.
- An AI application is driven by a **model**, which never challenges. It just
  states a wrong number very confidently.

So the contract has to be explicit. A data product card states:

- which caliber version the numbers are on (`caliber_version`)
- which quality rules the data must have passed (`quality_gate`)
- how fresh the data is (`freshness`)

Missing any one of the three lets a downstream model present a stale or
unvalidated number as fact.

This module loads the cards and **rejects dangling references** — a card that
names a metric, a rule code or a caliber version that does not exist is a
contract that lies, and a lying contract is worse than no contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..data.dm_views import (
    DM_CASH_VIEWS,
    DM_INVENTORY_VIEWS,
    DM_RECORD_VIEWS,
    view_for_metric,
)

__all__ = [
    "DataProduct",
    "DataProductContract",
    "DataProductRegistry",
    "ContractViolation",
    "data_products_path",
    "load_data_products",
    "CHATBI_DM_VIEWS",
    "serves_ai_application",
]

# D0 Task 5：ChatBI 的唯一合法数据对象 = 已发布 DM 视图。
CHATBI_DM_VIEWS: frozenset[str] = frozenset(
    (*DM_CASH_VIEWS, *DM_INVENTORY_VIEWS, *DM_RECORD_VIEWS)
)


def serves_ai_application(consumers: tuple[str, ...] | list[str]) -> bool:
    """这张卡有没有直接喂给 AI 应用（模型不会质疑来源）。"""
    return any(str(c).startswith("ai-application:") for c in consumers)


class ContractViolation(ValueError):
    """A data product card references something that does not exist."""

    def __init__(self, product_id: str, kind: str, value: str) -> None:
        self.product_id = product_id
        self.kind = kind
        self.value = value
        super().__init__(
            f"数据产品 {product_id} 引用了不存在的{kind}: {value}"
        )


@dataclass(frozen=True)
class DataProductContract:
    """The promise a data product makes to its consumers."""

    freshness: str = ""
    quality_gate: tuple[str, ...] = ()
    caliber_version: str = ""
    # T32: 契约要声明它服务的**全部**口径版本 —— 一张只写 1.0.0 的卡，
    # 却在服务表里躺着 2.0.0 的行，那是在骗下游。
    caliber_versions: tuple[str, ...] = ()
    access: str = ""
    unit: str = ""
    # D0 Task 5：水位只报有来源的值；没来源就是 unknown，不许假造成「已验」。
    source_watermark: str = "unknown"


@dataclass(frozen=True)
class DataProduct:
    """One data product card."""

    id: str
    name: str
    domain: str = ""
    layer: str = ""
    serving_table: str = ""
    # D0 Task 5：ChatBI 只认已发布的 DM 视图。serving_table 保留给 BI 等
    # 内部消费者做向后兼容，业务/模型消费一律看 serving_views。
    serving_views: tuple[str, ...] = ()
    grain: str = ""
    description: str = ""
    metrics: tuple[str, ...] = ()
    contract: DataProductContract = field(default_factory=DataProductContract)
    consumers: tuple[str, ...] = ()
    sla: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        """The compact form used in list responses."""
        return {
            "id": self.id,
            "name": self.name,
            "domain": self.domain,
            "layer": self.layer,
            "serving_table": self.serving_table,
            "serving_views": list(self.serving_views),
            "grain": self.grain,
            "metric_count": len(self.metrics),
            "metrics": list(self.metrics),
            "consumers": list(self.consumers),
            "freshness": self.contract.freshness,
            "caliber_version": self.contract.caliber_version,
            "caliber_versions": list(self.contract.caliber_versions),
            "quality_gate": list(self.contract.quality_gate),
        }

    def detail(self) -> dict[str, Any]:
        """The full form, including the contract and the SLA."""
        return {
            **self.summary(),
            "description": self.description,
            "contract": {
                "freshness": self.contract.freshness,
                "quality_gate": list(self.contract.quality_gate),
                "caliber_version": self.contract.caliber_version,
                "caliber_versions": list(self.contract.caliber_versions),
                "access": self.contract.access,
                "unit": self.contract.unit,
                "source_watermark": self.contract.source_watermark,
            },
            "sla": dict(self.sla),
        }


@dataclass
class DataProductRegistry:
    """All data product cards, indexed by id."""

    version: str = "v1"
    updated_at: str = ""
    products: dict[str, DataProduct] = field(default_factory=dict)

    def get(self, product_id: str) -> DataProduct | None:
        return self.products.get(product_id)

    def for_metric(self, metric_id: str) -> list[DataProduct]:
        """Which data products serve a given metric."""
        return [p for p in self.products.values() if metric_id in p.metrics]

    def for_metrics(self, metric_ids: list[str]) -> list[DataProduct]:
        """Data products that cover *any* of the given metrics."""
        wanted = set(metric_ids)
        return [p for p in self.products.values() if wanted & set(p.metrics)]

    def for_domain(self, domain: str) -> list[DataProduct]:
        return [p for p in self.products.values() if p.domain == domain]


def data_products_path(name: str = "data-products-v1.yaml") -> Path:
    """Path to the packaged data product catalog."""
    from .assets import resolve_asset_dir

    return resolve_asset_dir("catalogs", name)


def _load_contract(raw: Any) -> DataProductContract:
    if not isinstance(raw, dict):
        return DataProductContract()
    return DataProductContract(
        freshness=str(raw.get("freshness") or ""),
        quality_gate=tuple(str(x) for x in (raw.get("quality_gate") or ())),
        caliber_version=str(raw.get("caliber_version") or ""),
        caliber_versions=tuple(
            str(x) for x in (raw.get("caliber_versions") or ())
        ),
        access=str(raw.get("access") or ""),
        unit=str(raw.get("unit") or ""),
        source_watermark=str(raw.get("source_watermark") or "unknown"),
    )


def load_data_products(
    path: Path | str | None = None,
    *,
    known_metrics: set[str] | None = None,
    known_rules: set[str] | None = None,
    known_versions: set[str] | None = None,
    # T32: 指标 → 它实际服务的口径版本集合。用来校验契约有没有漏声明版本。
    metric_versions: dict[str, set[str]] | None = None,
    strict: bool = True,
) -> DataProductRegistry:
    """Load the data product cards.

    `known_metrics` / `known_rules` turn on the dangling-reference check.
    `known_versions` does the same for the caliber version the card promises —
    a contract that names a caliber version nobody ever published is a lying contract.
    When `strict` is True a dangling reference raises :class:`ContractViolation`;
    otherwise the offending card is dropped and the rest still load.
    """
    target = Path(path) if path is not None else data_products_path()
    if not target.is_file():
        return DataProductRegistry()
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}

    registry = DataProductRegistry(
        version=str(data.get("version") or "v1"),
        updated_at=str(data.get("updated_at") or ""),
    )

    for raw in data.get("data_products") or []:
        if not isinstance(raw, dict):
            continue
        pid = str(raw.get("id") or "")
        if not pid:
            continue
        product = DataProduct(
            id=pid,
            name=str(raw.get("name") or ""),
            domain=str(raw.get("domain") or ""),
            layer=str(raw.get("layer") or ""),
            serving_table=str(raw.get("serving_table") or ""),
            serving_views=tuple(str(x) for x in (raw.get("serving_views") or ())),
            grain=str(raw.get("grain") or ""),
            description=str(raw.get("description") or ""),
            metrics=tuple(str(x) for x in (raw.get("metrics") or ())),
            contract=_load_contract(raw.get("contract")),
            consumers=tuple(str(x) for x in (raw.get("consumers") or ())),
            sla=dict(raw.get("sla") or {}),
        )

        violations: list[ContractViolation] = []
        if known_metrics is not None:
            for mid in product.metrics:
                if mid not in known_metrics:
                    violations.append(ContractViolation(pid, "指标", mid))
        if known_rules is not None:
            for code in product.contract.quality_gate:
                if code not in known_rules:
                    violations.append(ContractViolation(pid, "质量规则", code))
        if known_versions is not None and product.contract.caliber_version:
            if product.contract.caliber_version not in known_versions:
                violations.append(
                    ContractViolation(pid, "口径版本", product.contract.caliber_version)
                )
        # T32: 声明的版本集合必须真实存在。
        for version in product.contract.caliber_versions:
            if known_versions is not None and version not in known_versions:
                violations.append(ContractViolation(pid, "口径版本", version))
        # T32: 漏声明版本 = 契约在骗下游。
        # 卡上写 1.0.0，但服务表里还躺着 2.0.0 的行 —— 下游按契约理解就会算错。
        if metric_versions is not None:
            served: set[str] = set()
            for mid in product.metrics:
                served |= metric_versions.get(mid, set())
            declared = set(product.contract.caliber_versions)
            if product.contract.caliber_version:
                declared.add(product.contract.caliber_version)
            for missing in sorted(served - declared):
                violations.append(
                    ContractViolation(pid, "未声明的口径版本", missing)
                )
        # D0 Task 5：面向 AI 应用的产品只能声明已发布的 DM 视图。
        # 模型不会质疑来源；卡上写物理表，等于给它留了一条绕过 DM 的后门。
        if serves_ai_application(product.consumers):
            if not product.serving_views:
                violations.append(
                    ContractViolation(pid, "DM 服务视图", "（未声明）")
                )
            for view in product.serving_views:
                if view not in CHATBI_DM_VIEWS:
                    violations.append(ContractViolation(pid, "DM 服务视图", view))
            # 「卡上写了视图」还不够：每个指标必须落在服务它的那张视图里。
            # M02 挂 dm_payment_daily 会被全部门禁放行，但数字是错的 —— 这就是伪装。
            for metric_id in product.metrics:
                needed = view_for_metric(metric_id)
                if needed and needed not in product.serving_views:
                    violations.append(
                        ContractViolation(
                            pid, "指标对应的 DM 视图", f"{metric_id} 需要 {needed}"
                        )
                    )
        if violations:
            if strict:
                raise violations[0]
            continue
        registry.products[pid] = product

    return registry
