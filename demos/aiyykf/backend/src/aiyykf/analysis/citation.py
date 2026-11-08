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

from datetime import date
from typing import Any

from ..core.contracts import CaliberCitation
from .catalog import MetricCatalog

__all__ = [
    "build_caliber_citations",
    "caliber_summary_line",
]


def _as_of_from_spec(period: dict[str, Any] | None, as_of: str | None) -> date:
    """The date at which the caliber version is resolved.

    A period query resolves at its **start** — asking for 2026-01 means
    "the caliber that was in effect when 2026-01 happened".
    """
    if as_of:
        try:
            return date.fromisoformat(str(as_of)[:10])
        except ValueError:
            return date.today()
    if period:
        try:
            return date.fromisoformat(str(period.get("start")))
        except (ValueError, TypeError):
            return date.today()
    return date.today()


def build_caliber_citations(
    catalog: MetricCatalog,
    metric_ids: list[str] | tuple[str, ...],
    *,
    period: dict[str, Any] | None = None,
    as_of: str | None = None,
) -> list[CaliberCitation]:
    """Build the structured caliber citations for a set of metrics.

    The version is resolved against the query period, so the card says
    "M02 v1.0.0" for a January query and "M02 v2.0.0" for a February one —
    which is exactly the fact the reader needs.
    """
    target = _as_of_from_spec(period, as_of)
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
            try:
                version = catalog.version_at(metric_id, target)
            except Exception:  # noqa: BLE001 — a broken chain must not break the query
                version = metric.versions[0]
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
