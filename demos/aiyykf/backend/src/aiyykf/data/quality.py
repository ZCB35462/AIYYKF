"""数据标准与质量规则库（T42）。

Why this module exists
---------------------
Before T42 the dataset validators were a handful of hard-coded ``if`` blocks
in ``data/validators.py``. They ran, but they were not auditable: asked why a
particular check existed, the only answer was "because I wrote an if".

A rule with a code, a severity and a rationale is a different thing: it can
be referenced from a report, attributed to an owner, and used as a gate.

This module loads ``assets/standards/data-standards-v1.yaml`` and exposes:

- :class:`QualityRule` / :class:`DataStandard` — the rule definitions
- :func:`load_quality_rules` — the rule library
- :func:`score_report` — severity-weighted quality score

The *execution* of the rules lives in ``data/validators.py``; this module owns
the *definitions* so that both the validator and the report renderer agree on
codes, severities and rationales.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

__all__ = [
    "DataStandard",
    "QualityRule",
    "QualityRuleLibrary",
    "load_quality_rules",
    "severity_weight",
    "standards_path",
]


# 严重级别权重：blocker 权重最高（不通过就不能用），warning 次之，info 最低。
_SEVERITY_WEIGHT: dict[str, int] = {"blocker": 10, "warning": 3, "info": 1}


def severity_weight(severity: str) -> int:
    """Weight of a severity level. Unknown levels count as warnings."""
    return _SEVERITY_WEIGHT.get(str(severity or "").strip().lower(), 3)


@dataclass(frozen=True)
class DataStandard:
    """A data standard (STD-xxx): how a field must be stored or encoded."""

    code: str
    name: str
    domain: str = ""
    rule: str = ""
    applies_to: tuple[str, ...] = ()
    severity: str = "warning"
    rationale: str = ""


@dataclass(frozen=True)
class QualityRule:
    """A quality rule (QR-xxx): one executable invariant on the data."""

    code: str
    name: str
    category: str = ""
    severity: str = "warning"
    expression: str = ""
    rationale: str = ""
    on_fail: str = "report_only"

    @property
    def blocks_activation(self) -> bool:
        """Whether a failure of this rule must block dataset activation."""
        return self.severity == "blocker" and self.on_fail == "block_activation"


@dataclass
class QualityRuleLibrary:
    """The rule library: standards + quality rules, loaded from one YAML."""

    version: str = "v1"
    updated_at: str = ""
    standards: dict[str, DataStandard] = field(default_factory=dict)
    rules: dict[str, QualityRule] = field(default_factory=dict)

    def rule(self, code: str) -> QualityRule | None:
        return self.rules.get(code)

    def blockers(self) -> list[QualityRule]:
        """Rules that must pass for a dataset to be activatable."""
        return [r for r in self.rules.values() if r.blocks_activation]

    def by_severity(self) -> dict[str, list[QualityRule]]:
        out: dict[str, list[QualityRule]] = {}
        for rule in self.rules.values():
            out.setdefault(rule.severity, []).append(rule)
        return out

    def by_category(self) -> dict[str, list[QualityRule]]:
        out: dict[str, list[QualityRule]] = {}
        for rule in self.rules.values():
            out.setdefault(rule.category, []).append(rule)
        return out


def standards_path(name: str = "data-standards-v1.yaml") -> Path:
    """Path to the packaged data standards / quality rules YAML."""
    from ..core.assets import resolve_asset_dir

    return resolve_asset_dir("standards", name)


def load_quality_rules(path: Path | str | None = None) -> QualityRuleLibrary:
    """Load the rule library from YAML.

    A missing file yields an empty library rather than an exception: the
    validator must keep working on a deployment that ships only the catalog.
    """
    target = Path(path) if path is not None else standards_path()
    if not target.is_file():
        return QualityRuleLibrary()
    data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}

    standards: dict[str, DataStandard] = {}
    for raw in data.get("standards") or []:
        if not isinstance(raw, dict):
            continue
        code = str(raw.get("code") or "")
        if not code:
            continue
        standards[code] = DataStandard(
            code=code,
            name=str(raw.get("name") or ""),
            domain=str(raw.get("domain") or ""),
            rule=str(raw.get("rule") or ""),
            applies_to=tuple(str(x) for x in (raw.get("applies_to") or ())),
            severity=str(raw.get("severity") or "warning"),
            rationale=str(raw.get("rationale") or ""),
        )

    rules: dict[str, QualityRule] = {}
    for raw in data.get("quality_rules") or []:
        if not isinstance(raw, dict):
            continue
        code = str(raw.get("code") or "")
        if not code:
            continue
        rules[code] = QualityRule(
            code=code,
            name=str(raw.get("name") or ""),
            category=str(raw.get("category") or ""),
            severity=str(raw.get("severity") or "warning"),
            expression=str(raw.get("expression") or ""),
            rationale=str(raw.get("rationale") or ""),
            on_fail=str(raw.get("on_fail") or "report_only"),
        )

    return QualityRuleLibrary(
        version=str(data.get("version") or "v1"),
        updated_at=str(data.get("updated_at") or ""),
        standards=standards,
        rules=rules,
    )
