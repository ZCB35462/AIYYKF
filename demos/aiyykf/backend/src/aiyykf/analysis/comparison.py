"""Period change hints (T08). v1 demo rule — not an industry standard.

Rule: D = B − C (base_cents − current_cents), require B > 0,
D ≥ 10000 cents AND 100×D ≥ 20×B → state "hit" (significant decline).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Comparability:
    same_scope: bool
    same_metric: bool
    same_snapshot: bool
    complete_periods: bool
    quality_ok: bool
    # T32: 第 6 门 —— 两期是不是同一版口径。
    # 跨版本对比默认 not_applicable，并附 DriftWarning。
    same_metric_version: bool = True

    @property
    def ready(self) -> bool:
        return (
            self.same_scope
            and self.same_metric
            and self.same_snapshot
            and self.complete_periods
            and self.quality_ok
            and self.same_metric_version
        )

    @property
    def gates(self) -> tuple[str, ...]:
        """The six comparability gates — handy for the answer card."""
        return (
            "same_scope",
            "same_metric",
            "same_snapshot",
            "complete_periods",
            "quality_ok",
            "same_metric_version",
        )


def complete_comparison() -> Comparability:
    """Test helper: fully comparable two-period inputs."""
    return Comparability(
        same_scope=True,
        same_metric=True,
        same_snapshot=True,
        complete_periods=True,
        quality_ok=True,
    )


@dataclass(frozen=True)
class ChangeHint:
    state: str  # hit | not_hit | not_applicable
    base_cents: int | None
    current_cents: int | None
    delta_cents: int | None
    rule: str = "D=B-C, B>0, D>=10000 and 100*D>=20*B (v1 demo)"
    reason: str = ""


def evaluate_change(
    base_cents: int | None,
    current_cents: int | None,
    comparability: Comparability,
) -> ChangeHint:
    if base_cents is None or current_cents is None:
        return ChangeHint(
            state="not_applicable",
            base_cents=base_cents,
            current_cents=current_cents,
            delta_cents=None,
            reason="缺少基期或本期金额",
        )
    if not isinstance(base_cents, int) or not isinstance(current_cents, int):
        return ChangeHint(
            state="not_applicable",
            base_cents=None,
            current_cents=None,
            delta_cents=None,
            reason="金额必须为整数分",
        )
    if not comparability.ready:
        return ChangeHint(
            state="not_applicable",
            base_cents=base_cents,
            current_cents=current_cents,
            delta_cents=None,
            reason="比较条件不完整或质量未通过",
        )
    if base_cents <= 0:
        return ChangeHint(
            state="not_applicable",
            base_cents=base_cents,
            current_cents=current_cents,
            delta_cents=None,
            reason="基期非正，不适用变化提示",
        )

    delta = base_cents - current_cents
    hit = delta >= 10000 and (100 * delta) >= (20 * base_cents)
    return ChangeHint(
        state="hit" if hit else "not_hit",
        base_cents=base_cents,
        current_cents=current_cents,
        delta_cents=delta,
        reason="显著下降" if hit else "未达显著下降阈值",
    )
