"""A9: the caliber drift detection, tested on its own.

Plan 02 (T08) promised 'tests/test_caliber_drift.py' and named it in the
acceptance command. The file never existed.

Drift is the most expensive quiet failure in BI. When a caliber changes
mid-year, "this year vs last year" spans the change point: the two
numbers are computed under *different* definitions, and their difference
means nothing. The system returns two plausible numbers and the user
reads the delta as business signal.

The rule this file pins down:

    **no warning, no numbers.**

So the drift check must return a warning whenever the compared periods
used different versions, and the warning must offer the reader a way out
rather than silently choosing for them.
"""

from __future__ import annotations

from datetime import date

from aiyykf.analysis.caliber import CaliberChange, MetricVersion
from aiyykf.analysis.drift import DriftWarning, check_drift


def _version(semver: str, valid_from: str, valid_to: str | None = None, **kw) -> MetricVersion:
    return MetricVersion(
        semver=semver,
        valid_from=date.fromisoformat(valid_from),
        valid_to=date.fromisoformat(valid_to) if valid_to else None,
        status=kw.pop("status", "active"),
        definition=kw.pop("definition", f"{semver} 的定义"),
        includes=kw.pop("includes", ("含 A",)),
        excludes=kw.pop("excludes", ("不含 B",)),
        change_log=kw.pop(
            "change_log",
            (
                CaliberChange(
                    type="caliber",
                    reason=kw.pop("reason", "退款口径调整"),
                    author="数据组",
                    approved_by="口径委员会",
                    date=kw.pop("change_date", valid_from),
                    migration_note="历史数据需重算",
                ),
            ),
        ),
    )


def _periods_same_version():
    v = _version("1.0.0", "2026-01-01")
    return check_drift(
        "M02",
        [(date(2026, 1, 1), date(2026, 2, 1)), (date(2026, 2, 1), date(2026, 3, 1))],
        [
            (v, date(2026, 1, 1), date(2026, 2, 1)),
            (v, date(2026, 2, 1), date(2026, 3, 1)),
        ],
        metric_name="成功退款金额",
    )


def _periods_across_a_change():
    v1 = _version("1.0.0", "2026-01-01", "2026-03-31")
    v2 = _version("2.0.0", "2026-04-01")
    return check_drift(
        "M02",
        [(date(2026, 1, 1), date(2026, 2, 1)), (date(2026, 4, 1), date(2026, 5, 1))],
        [
            (v1, date(2026, 1, 1), date(2026, 2, 1)),
            (v2, date(2026, 4, 1), date(2026, 5, 1)),
        ],
        metric_name="成功退款金额",
    )


# ---------------------------------------------------------------------------
# no drift -> no warning
# ---------------------------------------------------------------------------


def test_the_same_version_across_both_periods_produces_no_warning() -> None:
    """没有漂移就不该有警告 —— 到处报警等于没有报警。"""
    assert _periods_same_version() is None


def test_no_periods_produces_no_warning() -> None:
    assert check_drift("M02", [], []) is None


# ---------------------------------------------------------------------------
# drift -> a warning that blocks the comparison
# ---------------------------------------------------------------------------


def test_two_versions_across_the_periods_produce_a_warning() -> None:
    warning = _periods_across_a_change()
    assert warning is not None
    assert warning.metric_id == "M02"


def test_a_drift_blocks_the_comparison() -> None:
    """漂移必须挡住比较 —— 不挡的话两个数就已经给出去了。"""
    warning = _periods_across_a_change()
    assert warning is not None
    assert warning.blocks_comparison is True


def test_the_warning_names_the_metric() -> None:
    warning = _periods_across_a_change()
    assert warning is not None
    assert warning.metric_name == "成功退款金额"


def test_the_warning_lists_both_versions_with_their_periods() -> None:
    """读者要能看到「哪一段用的是哪一版」。"""
    warning = _periods_across_a_change()
    assert warning is not None
    assert len(warning.versions) == 2
    semvers = {v["semver"] for v in warning.versions}
    assert semvers == {"1.0.0", "2.0.0"}
    for v in warning.versions:
        assert v["period_start"]
        assert v["period_end"]
        assert v["valid_from"]


def test_the_warning_says_why_and_who_approved() -> None:
    """「为什么变了、谁拍的」是读者判断能不能信的依据。"""
    warning = _periods_across_a_change()
    assert warning is not None
    assert warning.change_reason
    assert warning.change_date
    assert warning.approved_by


# ---------------------------------------------------------------------------
# the way out
# ---------------------------------------------------------------------------


def test_the_warning_offers_three_ways_out() -> None:
    """不替用户做选择，但必须给选择。"""
    warning = _periods_across_a_change()
    assert warning is not None
    keys = {o.key for o in warning.options}
    assert keys == {"recompute_new", "recompute_old", "annotate"}


def test_exactly_one_option_is_recommended() -> None:
    """都推荐 = 都没推荐。"""
    warning = _periods_across_a_change()
    assert warning is not None
    recommended = [o for o in warning.options if o.recommended]
    assert len(recommended) == 1


def test_every_option_has_a_label() -> None:
    warning = _periods_across_a_change()
    assert warning is not None
    for o in warning.options:
        assert o.label, o.key


# ---------------------------------------------------------------------------
# the summary is what the API actually returns
# ---------------------------------------------------------------------------


def test_the_summary_is_json_shaped() -> None:
    import json

    warning = _periods_across_a_change()
    assert warning is not None
    dumped = json.dumps(warning.summary(), ensure_ascii=False)
    assert "blocks_comparison" in dumped
    assert "options" in dumped


def test_the_summary_says_it_blocks_the_comparison() -> None:
    warning = _periods_across_a_change()
    assert warning is not None
    assert warning.summary()["blocks_comparison"] is True


def test_the_summary_carries_the_option_keys_and_labels() -> None:
    warning = _periods_across_a_change()
    assert warning is not None
    options = warning.summary()["options"]
    assert {o["key"] for o in options} == {"recompute_new", "recompute_old", "annotate"}
    assert all(o["label"] for o in options)
