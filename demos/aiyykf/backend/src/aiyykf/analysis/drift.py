"""口径漂移检测（T32）。

Why this module exists
---------------------
When a caliber changes on 2026-04-01, a "this year vs last year" question
spans the change point. The two numbers are then computed under *different*
definitions — and their difference is meaningless.

The failure mode is quiet: the system returns two plausible numbers and the
user reads the delta as business signal. In BI this is the single most
expensive kind of wrong.

So: **no warning, no numbers**. When the versions differ across a comparison,
the answer must carry a drift warning with three explicit ways out:

1. ``recompute_new``  — recompute the base period under the new caliber
2. ``recompute_old``  — recompute the current period under the old caliber
3. ``annotate``       — show both numbers with their versions labelled

Choosing for the user is not this module`s job. Warning is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Sequence

from .caliber import MetricVersion

__all__ = [
    "DriftOption",
    "DriftWarning",
    "check_drift",
]


@dataclass(frozen=True)
class DriftOption:
    """One way out of a caliber drift."""

    key: str
    label: str
    recommended: bool = False


@dataclass(frozen=True)
class DriftWarning:
    """A caliber drift between two periods of the same question."""

    metric_id: str
    metric_name: str = ""
    versions: tuple[dict[str, Any], ...] = ()
    change_reason: str = ""
    change_date: str = ""
    approved_by: str = ""
    migration_note: str = ""
    options: tuple[DriftOption, ...] = ()

    @property
    def blocks_comparison(self) -> bool:
        """A drift must be resolved before the two numbers may be compared."""
        return True

    def summary(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "metric_name": self.metric_name,
            "versions": list(self.versions),
            "change_reason": self.change_reason,
            "change_date": self.change_date,
            "approved_by": self.approved_by,
            "migration_note": self.migration_note,
            "blocks_comparison": self.blocks_comparison,
            "options": [
                {"key": o.key, "label": o.label, "recommended": o.recommended}
                for o in self.options
            ],
        }


_DEFAULT_OPTIONS = (
    DriftOption("recompute_new", "按新口径重算历史（推荐）", recommended=True),
    DriftOption("recompute_old", "按旧口径重算当期"),
    DriftOption("annotate", "分别标注口径后并列展示"),
)


def _period_span(
    periods: Sequence[tuple[date, date]],
) -> tuple[date, date] | None:
    """The outer span of all periods."""
    if not periods:
        return None
    starts = [p[0] for p in periods]
    ends = [p[1] for p in periods]
    return min(starts), max(ends)


def check_drift(
    metric_id: str,
    periods: Sequence[tuple[date, date]],
    versions_by_period: Sequence[tuple[MetricVersion, date, date]],
    metric_name: str = "",
) -> DriftWarning | None:
    """Detect a caliber change across the compared periods.

    ``versions_by_period`` carries the version resolved for each period
    together with that period`s start and end. When the periods span a
    version boundary, the versions differ and a warning is produced.

    Returns ``None`` when every period used the same version.
    """
    if not versions_by_period:
        return None
    distinct = {v.semver for v, _s, _e in versions_by_period}
    if len(distinct) <= 1:
        return None

    # 找到发生变化的那个版本（valid_from 最大的那个）
    newest = max(versions_by_period, key=lambda item: item[0].valid_from)
    version = newest[0]

    change = version.change_log[-1] if version.change_log else None
    span = _period_span(periods)

    return DriftWarning(
        metric_id=metric_id,
        metric_name=metric_name,
        versions=tuple(
            {
                "semver": v.semver,
                "period_start": s.isoformat(),
                "period_end": e.isoformat(),
                "valid_from": v.valid_from.isoformat(),
                "valid_to": v.valid_to.isoformat() if v.valid_to else None,
                "status": v.status,
            }
            for v, s, e in versions_by_period
        ),
        change_reason=(change.reason if change else ""),
        change_date=(change.date if change else version.valid_from.isoformat()),
        approved_by=(change.approved_by if change else ""),
        migration_note=(change.migration_note if change else ""),
        options=_DEFAULT_OPTIONS,
    )
