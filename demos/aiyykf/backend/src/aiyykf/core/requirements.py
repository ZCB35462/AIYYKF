"""需求单与验收追溯（T43）。

Why this module exists
---------------------
The demo has always had the shape of a *product*. It never had the shape of a
*project*. In a real data project a requirement has a number, a requester, an
owner and acceptance criteria — and when a number shows up in a report you
can say which requirement it answered.

That traceability is what makes "I delivered a data project" a checkable claim
instead of a story: requirement, caliber card, query record, acceptance list
— all four visible.

The chain is:

    requirement  ->  metrics (with caliber)  ->  query  ->  acceptance

``RequirementRegistry.trace(metric_ids)`` answers the middle question: which
requirements does this query satisfy?
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

__all__ = [
    "AcceptanceItem",
    "Requirement",
    "RequirementRegistry",
    "RequirementViolation",
    "load_requirements",
    "requirements_path",
]


class RequirementViolation(ValueError):
    """A requirement references something that does not exist."""

    def __init__(self, requirement_id: str, kind: str, value: str) -> None:
        self.requirement_id = requirement_id
        self.kind = kind
        self.value = value
        super().__init__(
            f"需求 {requirement_id} 引用了不存在的{kind}: {value}"
        )


@dataclass(frozen=True)
class AcceptanceItem:
    """One checkable acceptance criterion."""

    id: str
    text: str
    status: str = "pending"
    evidence: str = ""

    @property
    def verified(self) -> bool:
        return self.status == "verified"


@dataclass(frozen=True)
class Requirement:
    """One requirement ticket."""

    id: str
    title: str
    domain: str = ""
    requester: str = ""
    owner: str = ""
    description: str = ""
    metrics: tuple[str, ...] = ()
    acceptance: tuple[AcceptanceItem, ...] = ()
    status: str = "待启动"

    @property
    def acceptance_total(self) -> int:
        return len(self.acceptance)

    @property
    def acceptance_verified(self) -> int:
        return sum(1 for item in self.acceptance if item.verified)

    @property
    def fully_verified(self) -> bool:
        """Every acceptance criterion is checked."""
        return self.acceptance_total > 0 and self.acceptance_verified == self.acceptance_total


    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "domain": self.domain,
            "requester": self.requester,
            "owner": self.owner,
            "status": self.status,
            "metrics": list(self.metrics),
            "acceptance_total": self.acceptance_total,
            "acceptance_verified": self.acceptance_verified,
            "fully_verified": self.fully_verified,
        }

    def detail(self) -> dict[str, Any]:
        return {
            **self.summary(),
            "description": self.description,
            "acceptance": [
                {
                    "id": item.id,
                    "text": item.text,
                    "status": item.status,
                    "evidence": item.evidence,
                    "verified": item.verified,
                }
                for item in self.acceptance
            ],
        }


@dataclass
class RequirementRegistry:
    """All requirement tickets, indexed by id."""

    version: str = "v1"
    updated_at: str = ""
    requirements: dict[str, Requirement] = field(default_factory=dict)

    def get(self, requirement_id: str) -> Requirement | None:
        return self.requirements.get(requirement_id)

    def for_metric(self, metric_id: str) -> list[Requirement]:
        return [r for r in self.requirements.values() if metric_id in r.metrics]

    def trace(self, metric_ids: list[str]) -> list[Requirement]:
        """Which requirements does a query over these metrics satisfy?

        A query satisfies a requirement when it uses at least one of the
        requirement`s metrics. Partial coverage still counts, but the
        caller can tell how much of the requirement the query actually
        touched — a query using one of three metrics did not fully answer it.
        """
        wanted = set(metric_ids)
        return [
            r
            for r in self.requirements.values()
            if wanted & set(r.metrics)
        ]

    def coverage(self, metric_ids: list[str]) -> list[dict[str, Any]]:
        """Trace with the coverage detail the answer card shows."""
        wanted = set(metric_ids)
        out: list[dict[str, Any]] = []
        for r in self.requirements.values():
            hit = wanted & set(r.metrics)
            if not hit:
                continue
            out.append(
                {
                    "id": r.id,
                    "title": r.title,
                    "domain": r.domain,
                    "owner": r.owner,
                    "status": r.status,
                    "metrics": list(r.metrics),
                    "matched_metrics": sorted(hit),
                    "coverage": f"{len(hit)}/{len(r.metrics)}",
                    "fully_covered": len(hit) == len(r.metrics),
                }
            )
        return out

    def verification_summary(self) -> dict[str, Any]:
        """How much of the delivery is actually verified."""
        total = sum(r.acceptance_total for r in self.requirements.values())
        verified = sum(r.acceptance_verified for r in self.requirements.values())
        return {
            "requirement_count": len(self.requirements),
            "acceptance_total": total,
            "acceptance_verified": verified,
            "acceptance_pending": total - verified,
            "fully_verified_requirements": sum(
                1 for r in self.requirements.values() if r.fully_verified
            ),
        }


def requirements_path(name: str = "reqs-v1.yaml") -> Path:
    """Path to the packaged requirement catalog."""
    from .assets import resolve_asset_dir

    return resolve_asset_dir("requirements", name)


def load_requirements(
    path: Path | str | None = None,
    *,
    known_metrics: set[str] | None = None,
    strict: bool = True,
) -> RequirementRegistry:
    """Load the requirement tickets.

    With `known_metrics` given, a requirement naming a metric that does
    not exist is rejected — the same dangling-reference rule as the data
    product cards (T42b).
    """
    target = Path(path) if path is not None else requirements_path()
    if not target.is_file():
        return RequirementRegistry()
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}

    registry = RequirementRegistry(
        version=str(data.get("version") or "v1"),
        updated_at=str(data.get("updated_at") or ""),
    )

    for raw in data.get("requirements") or []:
        if not isinstance(raw, dict):
            continue
        rid = str(raw.get("id") or "")
        if not rid:
            continue
        metrics = tuple(str(x) for x in (raw.get("metrics") or ()))
        acceptance = []
        for item in raw.get("acceptance") or []:
            if not isinstance(item, dict):
                continue
            acceptance.append(
                AcceptanceItem(
                    id=str(item.get("id") or ""),
                    text=str(item.get("text") or ""),
                    status=str(item.get("status") or "pending"),
                    evidence=str(item.get("evidence") or ""),
                )
            )
        requirement = Requirement(
            id=rid,
            title=str(raw.get("title") or ""),
            domain=str(raw.get("domain") or ""),
            requester=str(raw.get("requester") or ""),
            owner=str(raw.get("owner") or ""),
            description=str(raw.get("description") or ""),
            metrics=metrics,
            acceptance=tuple(acceptance),
            status=str(raw.get("status") or "待启动"),
        )

        if known_metrics is not None:
            bad = [m for m in metrics if m not in known_metrics]
            if bad:
                violation = RequirementViolation(rid, "指标", bad[0])
                if strict:
                    raise violation
                continue
        registry.requirements[rid] = requirement

    return registry
