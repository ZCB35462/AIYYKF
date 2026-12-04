"""口径引用（T33）—— 答案卡上「这个数是怎么算的」的结构化投影。

Why this module exists
---------------------
The answer card used to end with a paragraph written by the model: a free-text
description of how the number was calculated. That is a credibility hole:

- the model never challenges a number it was handed, and
- a free-text caliber statement can drift away from the catalog without
  anyone noticing.

The fix is mechanical: **the caliber statement is a projection of the
catalog, not a sentence the model wrote.** The model may add commentary, but
the caliber itself comes from the data side, with its version attached.

This is also why the drift warning (T32) belongs on the card: when two
periods were computed under different caliber versions, the reader has to
see that before the number, not after.
"""

from __future__ import annotations

from typing import Any

from ..core.contracts import CaliberCitation
from .catalog import MetricCatalog

__all__ = [
    "build_caliber_citations",
    "caliber_summary_line",
]


def build_caliber_citations(
    catalog: MetricCatalog,
    metric_ids: list[str] | tuple[str, ...],
    *,
    period: dict[str, Any] | None = None,
    as_of: str | None = None,
) -> list[CaliberCitation]:
    """Build the structured caliber citations for a set of metrics.

    计划 25 R3（口径单版化）：引用标注目录的**当前版本**（current），
    不随查询期间变化 —— 全期间同一口径出数，天然可比。
    版本链退为口径卡的变更历史（change_reason / approved_by 取当前版变更记录）。
    period / as_of 参数保留签名兼容，不再参与版本选择。
    """
    citations: list[CaliberCitation] = []
    for metric_id in metric_ids:
        metric = catalog.metrics.get(metric_id)
        if metric is None:
            continue
        semver = ""
        definition = metric.formula
        includes: list[str] = []
        excludes: list[str] = []
        unit = metric.unit
        grain_note = ""
        valid_from = ""
        valid_to: str | None = None
        change_reason = ""
        approved_by = ""
        if metric.caliber is not None:
            definition = metric.caliber.definition or definition
            includes = list(metric.caliber.includes)
            excludes = list(metric.caliber.excludes)
            grain_note = metric.caliber.grain_note
        if metric.versions:
            # 当前版 = valid_from 最大的那条；历史版本只作变更历史展示。
            version = max(metric.versions, key=lambda v: v.valid_from)
            semver = version.semver
            valid_from = version.valid_from.isoformat()
            valid_to = version.valid_to.isoformat() if version.valid_to else None
            definition = version.definition or definition
            if version.includes:
                includes = list(version.includes)
            if version.excludes:
                excludes = list(version.excludes)
            grain_note = version.grain_note or grain_note
            if version.change_log:
                change = version.change_log[-1]
                change_reason = change.reason
                approved_by = change.approved_by
        citations.append(
            CaliberCitation(
                metric_id=metric_id,
                name=metric.name,
                semver=semver,
                definition=definition,
                includes=includes,
                excludes=excludes,
                unit=unit,
                grain_note=grain_note,
                valid_from=valid_from,
                valid_to=valid_to,
                change_reason=change_reason,
                approved_by=approved_by,
                source_version=catalog.version,
                calculation_basis="current_uniform",
                effective_dates_role="governance_record",
            )
        )
    return citations


def caliber_summary_line(citations: list[CaliberCitation]) -> str:
    """A one-line caliber summary for places that only take text.

    Example: "支付成功金额 v1.0.0；成功退款金额 v2.0.0"
    """
    parts = []
    for c in citations:
        label = c.name or c.metric_id
        if c.semver:
            parts.append(f"{label} v{c.semver}")
        else:
            parts.append(label)
    return "；".join(parts)
