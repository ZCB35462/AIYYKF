"""T19 preferences: personal whitelist prefs cannot change shared formulas."""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.core.identity import AccessDenied, Identity
from aiyykf.improvement.preferences import (
    ALLOWED_PREFERENCE_KEYS,
    PreferenceService,
    PreferenceValueTypeError,
    UnknownPreferenceKey,
)


def _ops(user_id: str = "ops_east") -> Identity:
    return Identity(
        user_id=user_id,
        capabilities=frozenset({"submit_feedback", "view_own_feedback", "run_analysis"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


@pytest.fixture
def prefs(tmp_path: Path) -> PreferenceService:
    return PreferenceService()


# --- must-test: personal prefs cannot change shared formulas ----------------


def test_personal_prefs_cannot_change_shared_formulas(prefs: PreferenceService) -> None:
    # shared formula keys are not in the personal whitelist
    for key in ("metric_formula", "M03.formula", "formula", "catalog", "metric_catalog"):
        with pytest.raises(UnknownPreferenceKey):
            prefs.set_preference(_ops(), key, "M01-M02+100", expected_revision=0)

    # and an allowed key still cannot smuggle formula text into shared catalog
    view = prefs.set_preference(
        _ops(), "amount_display_unit", "yuan", expected_revision=0
    )
    assert view.key == "amount_display_unit"
    assert view.value == "yuan"
    assert view.shared_formula is None


def test_allowed_keys_are_display_and_scope_only() -> None:
    # plan: 金额单位 / 受支持图表 / 有权默认筛选 — no metric formula keys
    # ChatBI交付包 V1.1 规则7：业务推演开关（on/off）加入个人白名单
    assert ALLOWED_PREFERENCE_KEYS == frozenset(
        {
            "amount_display_unit",
            "chart_type",
            "default_filter_scope",
            "deduction_enabled",
        }
    )


def test_unknown_key_rejected(prefs: PreferenceService) -> None:
    with pytest.raises(UnknownPreferenceKey):
        prefs.set_preference(_ops(), "theme", "dark", expected_revision=0)


def test_value_type_checked(prefs: PreferenceService) -> None:
    with pytest.raises(PreferenceValueTypeError):
        prefs.set_preference(_ops(), "amount_display_unit", "mg", expected_revision=0)
    with pytest.raises(PreferenceValueTypeError):
        prefs.set_preference(_ops(), "chart_type", "pie-3d", expected_revision=0)


def test_chart_type_accepts_pie_and_still_rejects_unknown(prefs: PreferenceService) -> None:
    """G1-A/G1-C：图表偏好白名单扩到 {bar, line, pie, table}；非法值仍拒绝。"""
    view = prefs.set_preference(_ops(), "chart_type", "pie", expected_revision=0)
    assert view.value == "pie"
    assert view.shared_formula is None
    with pytest.raises(PreferenceValueTypeError):
        prefs.set_preference(_ops(), "chart_type", "scatter", expected_revision=1)


# --- expected_revision optimistic concurrency -------------------------------


def test_set_preference_revision_mismatch(prefs: PreferenceService) -> None:
    prefs.set_preference(_ops(), "amount_display_unit", "yuan", expected_revision=0)
    with pytest.raises(ValueError) as exc:
        prefs.set_preference(_ops(), "amount_display_unit", "cent", expected_revision=0)
    assert "revision" in str(exc.value).lower()
    # correct expected_revision succeeds
    view = prefs.set_preference(
        _ops(), "amount_display_unit", "cent", expected_revision=1
    )
    assert view.revision == 2


def test_revision_is_per_user(prefs: PreferenceService) -> None:
    prefs.set_preference(_ops("ops_east"), "amount_display_unit", "yuan", expected_revision=0)
    # west starts at 0 independently
    view = prefs.set_preference(_ops("ops_west"), "amount_display_unit", "cent", expected_revision=0)
    assert view.revision == 1
    assert view.user_id == "ops_west"


# --- delete: whitelist toggle off; historical explicit conditions preserved -


def test_delete_removes_personal_pref_only(prefs: PreferenceService) -> None:
    ops = _ops()
    prefs.set_preference(ops, "amount_display_unit", "yuan", expected_revision=0)
    # a historical explicit business condition recorded earlier this session
    prefs.record_explicit_condition(ops.user_id, {"region": "CN-EAST"})

    prefs.delete_preference(ops, "amount_display_unit")
    assert prefs.get_preference(ops, "amount_display_unit") is None
    # deleting default/pref does NOT destroy explicitly specified historical conditions
    assert prefs.list_explicit_conditions(ops.user_id) == [{"region": "CN-EAST"}]


def test_delete_unknown_key_is_noop_or_raises(prefs: PreferenceService) -> None:
    with pytest.raises(UnknownPreferenceKey):
        prefs.delete_preference(_ops(), "metric_formula")


def test_turn_explicit_condition_takes_priority_over_pref(
    prefs: PreferenceService,
) -> None:
    ops = _ops()
    prefs.set_preference(ops, "default_filter_scope", "CN-EAST", expected_revision=0)
    # a turn that explicitly sets conditions wins over the stored default
    effective = prefs.effective_scope(
        ops.user_id, turn_explicit={"default_filter_scope": "CN-ALL"}
    )
    assert effective["default_filter_scope"] == "CN-ALL"
    # without turn explicit, the pref applies
    assert prefs.effective_scope(ops.user_id)["default_filter_scope"] == "CN-EAST"


def test_list_mine_is_per_user(prefs: PreferenceService) -> None:
    prefs.set_preference(_ops("ops_east"), "chart_type", "bar", expected_revision=0)
    prefs.set_preference(_ops("ops_west"), "chart_type", "line", expected_revision=0)
    mine = prefs.list_mine(_ops("ops_east"))
    assert mine == {"chart_type": "bar"}


# --- auth-ish guard on set (capability not required for own prefs) ----------


def test_set_own_preference_no_special_capability_needed(
    prefs: PreferenceService,
) -> None:
    bare = Identity(user_id="nobody", capabilities=frozenset())
    view = prefs.set_preference(bare, "chart_type", "bar", expected_revision=0)
    assert view.user_id == "nobody"


def test_amount_unit_accepts_wan(prefs: PreferenceService) -> None:
    # 图07/计划 §2：金额显示单位为 元/万元；万元只是显示换算，不改变整数分事实。
    view = prefs.set_preference(_ops(), "amount_display_unit", "wan", expected_revision=0)
    assert view.value == "wan"
    with pytest.raises(PreferenceValueTypeError):
        prefs.set_preference(_ops(), "amount_display_unit", "wan2", expected_revision=1)
