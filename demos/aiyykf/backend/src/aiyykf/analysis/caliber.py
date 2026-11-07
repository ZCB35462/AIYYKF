"""指标口径版本链（T32）。

Why this module exists
---------------------
A caliber is a business decision, not a technical one. When it changes, three
things have to be true:

1. The new caliber has a **version** and an **effective date**.
2. The change has a **reason** and an **approver** — a caliber nobody approved
   is not a caliber, it is a bug with good manners.
3. A query that spans the change point must **not** silently return two
   numbers computed under different definitions. It has to warn, and offer
   three ways out.

The version resolution follows the same semantics as the knowledge module
(:mod:`aiyykf.knowledge.versions`): **overlapping ranges surface every match**,
conflicts are shown rather than silently collapsed to a winner.

The deliberate difference: this module resolves per *metric*, because a caliber
change is a per-metric business event, not a global one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Sequence

__all__ = [
    "CaliberChange",
    "CaliberError",
    "CaliberNotYetEffective",
    "CaliberOverlap",
    "MetricVersion",
    "resolve_version",
    "resolve_versions",
]


class CaliberError(ValueError):
    """A caliber version definition is invalid."""

    code = "CALIBER_INVALID"


class CaliberNotYetEffective(CaliberError):
    """The requested date is before the metric had any caliber version."""

    code = "CALIBER_NOT_YET_EFFECTIVE"


class CaliberOverlap(CaliberError):
    """Two caliber versions claim the same date range.

    The full conflict list is returned — silently picking one of them is
    exactly the failure this whole module exists to prevent.
    """

    code = "CALIBER_OVERLAP"

    def __init__(self, metric_id: str, conflicts: list[str]) -> None:
        self.metric_id = metric_id
        self.conflicts = conflicts
        super().__init__(
            f"指标 {metric_id} 的口径版本区间重叠: {'; '.join(conflicts)}"
        )


@dataclass(frozen=True)
class CaliberChange:
    """One entry in a version`s change log."""

    type: str = ""
    reason: str = ""
    author: str = ""
    approved_by: str = ""
    date: str = ""
    migration_note: str = ""


@dataclass(frozen=True)
class MetricVersion:
    """One version of a metric`s caliber."""

    semver: str
    valid_from: date
    valid_to: date | None = None
    status: str = "active"
    definition: str = ""
    includes: tuple[str, ...] = ()
    excludes: tuple[str, ...] = ()
    grain_note: str = ""
    change_log: tuple[CaliberChange, ...] = ()

    def contains(self, as_of: date) -> bool:
        if as_of < self.valid_from:
            return False
        if self.valid_to is not None and as_of > self.valid_to:
            return False
        return True

    @property
    def range_text(self) -> str:
        end = self.valid_to.isoformat() if self.valid_to else "至今"
        return f"{self.valid_from.isoformat()} ~ {end}"

    def summary(self) -> dict[str, Any]:
        return {
            "semver": self.semver,
            "valid_from": self.valid_from.isoformat(),
            "valid_to": self.valid_to.isoformat() if self.valid_to else None,
            "status": self.status,
            "definition": self.definition,
            "includes": list(self.includes),
            "excludes": list(self.excludes),
            "grain_note": self.grain_note,
            "change_log": [
                {
                    "type": c.type,
                    "reason": c.reason,
                    "author": c.author,
                    "approved_by": c.approved_by,
                    "date": c.date,
                    "migration_note": c.migration_note,
                }
                for c in self.change_log
            ],
        }


def _parse_date(value: Any, label: str) -> date:
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        raise CaliberError(f"{label} 不能为空")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise CaliberError(f"{label} 不是合法日期: {value!r}") from exc


def _parse_change(raw: Any) -> CaliberChange:
    if not isinstance(raw, dict):
        raise CaliberError("change_log 条目必须是对象")
    reason = str(raw.get("reason") or "").strip()
    approved_by = str(raw.get("approved_by") or "").strip()
    # 口径变更是业务决策：没有理由和审批人就不算一次口径变更。
    if not reason:
        raise CaliberError("change_log.reason 必填 —— 口径变更必须有理由")
    if not approved_by:
        raise CaliberError("change_log.approved_by 必填 —— 口径变更必须有人拍板")
    return CaliberChange(
        type=str(raw.get("type") or ""),
        reason=reason,
        author=str(raw.get("author") or ""),
        approved_by=approved_by,
        date=str(raw.get("date") or ""),
        migration_note=str(raw.get("migration_note") or ""),
    )


def parse_version(raw: dict[str, Any]) -> MetricVersion:
    """Parse one version entry from the catalog YAML."""
    if not isinstance(raw, dict):
        raise CaliberError("版本条目必须是对象")
    semver = str(raw.get("semver") or "").strip()
    if not semver:
        raise CaliberError("版本条目缺 semver")
    valid_from = _parse_date(raw.get("valid_from"), f"{semver}.valid_from")
    valid_to_raw = raw.get("valid_to")
    valid_to = _parse_date(valid_to_raw, f"{semver}.valid_to") if valid_to_raw else None
    if valid_to is not None and valid_from > valid_to:
        raise CaliberError(f"{semver} 的 valid_from 晚于 valid_to")
    caliber = raw.get("caliber") or {}
    if not isinstance(caliber, dict):
        raise CaliberError(f"{semver}.caliber 必须是对象")
    changes = tuple(_parse_change(c) for c in (raw.get("change_log") or ()))
    return MetricVersion(
        semver=semver,
        valid_from=valid_from,
        valid_to=valid_to,
        status=str(raw.get("status") or "active"),
        definition=str(caliber.get("definition") or ""),
        includes=tuple(str(x) for x in (caliber.get("includes") or ())),
        excludes=tuple(str(x) for x in (caliber.get("excludes") or ())),
        grain_note=str(caliber.get("grain_note") or ""),
        change_log=changes,
    )


def resolve_versions(
    versions: Sequence[MetricVersion],
    as_of: date,
    metric_id: str = "",
) -> MetricVersion:
    """Resolve the version in effect at ``as_of``.

    Raises :class:`CaliberOverlap` when more than one version claims the date —
    the full conflict list comes back with the exception.
    Raises :class:`CaliberNotYetEffective` when the date predates every version.
    """
    matches = [v for v in versions if v.contains(as_of)]
    if len(matches) > 1:
        raise CaliberOverlap(
            metric_id,
            [f"{v.semver} ({v.range_text})" for v in matches],
        )
    if not matches:
        earliest = min((v.valid_from for v in versions), default=None)
        raise CaliberNotYetEffective(
            f"指标 {metric_id} 在 {as_of.isoformat()} 还没有生效的口径版本"
            + (f"（最早生效日 {earliest.isoformat()}）" if earliest else "")
        )
    return matches[0]


def resolve_version(
    versions: Sequence[MetricVersion],
    as_of: date | str,
    metric_id: str = "",
) -> MetricVersion:
    """Resolve the version in effect at ``as_of`` (string date accepted)."""
    target = _parse_date(as_of, "as_of") if not isinstance(as_of, date) else as_of
    return resolve_versions(versions, target, metric_id)
