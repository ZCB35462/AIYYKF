"""T08 ChangeHint: dual threshold, integer cents, comparability gates."""

from __future__ import annotations

import pytest

from aiyykf.analysis.comparison import (
    Comparability,
    ChangeHint,
    complete_comparison,
    evaluate_change,
)


def test_change_hint_thresholds() -> None:
    cases = [
        (100000, 80000, "hit"),
        (100000, 85000, "not_hit"),
        (40000, 30000, "hit"),
        (10000, 7000, "not_hit"),
        (0, 0, "not_applicable"),
    ]
    for base, current, expected in cases:
        hint = evaluate_change(base, current, complete_comparison())
        assert hint.state == expected, (base, current, hint)


def test_change_hint_requires_positive_base() -> None:
    hint = evaluate_change(0, 100, complete_comparison())
    assert hint.state == "not_applicable"
    hint2 = evaluate_change(-5, 10, complete_comparison())
    assert hint2.state == "not_applicable"


def test_change_hint_incomplete_comparison_not_hit() -> None:
    incomplete = complete_comparison()
    incomplete = Comparability(
        same_scope=incomplete.same_scope,
        same_metric=incomplete.same_metric,
        same_snapshot=incomplete.same_snapshot,
        complete_periods=incomplete.complete_periods,
        quality_ok=False,
    )
    hint = evaluate_change(100000, 80000, incomplete)
    assert hint.state == "not_applicable"
    assert hint.reason


def test_change_hint_missing_data() -> None:
    hint = evaluate_change(100000, None, complete_comparison())
    assert hint.state == "not_applicable"


def test_change_hint_delta_is_integer_cents() -> None:
    hint = evaluate_change(100000, 80000, complete_comparison())
    assert hint.delta_cents == 20000
    assert isinstance(hint.delta_cents, int)
    assert hint.base_cents == 100000
    assert hint.current_cents == 80000
