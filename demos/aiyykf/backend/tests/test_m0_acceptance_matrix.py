"""M0-E03：验收摘要拒绝一切会撒谎的输入。

摘要会被 README/验收矩阵/面试包引用 —— 一个混进去的假数字会一路冒充证据。
五类输入必须**拒绝生成**（SummaryError），不是降级、不是修正：

1. 不一致计数（collected 对不上 passed+failed+skipped）；
2. 未带日期的历史成绩（旧 40/40、1578 冒充今日成绩）；
3. mock/stub 标 real（执行身份混写）；
4. 关键金额失败但平均分达标（关键面硬失败被均分掩盖）；
5. 缺依赖却标 pass（没测当过了）。

正向：metadata 不全的 pass 列 NOT RUN；带日期的历史成绩按套件/日期单列；
渲染出的 acceptance.md 只含摘要里的数字。
"""

from __future__ import annotations

import json

import pytest

from aiyykf.improvement.evidence_summary import (
    AcceptanceMatrix,
    EvidenceEntry,
    SummaryError,
    build_summary,
    facts_document,
    render_acceptance_markdown,
)


def _good(item_id: str = "AC01", **kw) -> EvidenceEntry:
    base = dict(
        item_id=item_id,
        status="pass",
        label="样例项",
        evidence_kind="unit-test",
        command="python -m pytest -q tests/test_x.py",
        exit_code=0,
        run_at="2026-11-09",
        execution_kind="test-double",
        source_path="direct",
    )
    base.update(kw)
    return EvidenceEntry(**base)


# ---------------------------------------------------------------------------
# 五类拒绝
# ---------------------------------------------------------------------------


def test_inconsistent_counts_are_rejected() -> None:
    entry = _good(counts={"collected": 10, "passed": 5, "failed": 2})
    with pytest.raises(SummaryError, match="计数不一致"):
        build_summary(AcceptanceMatrix(entries=(entry,)))


def test_an_undated_historical_score_is_rejected() -> None:
    """旧 40/40 不带日期 —— 就是把历史成绩冒充今日成绩。"""
    entry = _good(
        score=1.0,
        score_numerator=40,
        score_denominator=40,
        suite="legacy-rag-40",
        run_at="",
    )
    with pytest.raises(SummaryError, match="未带运行日期"):
        build_summary(AcceptanceMatrix(entries=(entry,)))


def test_a_mock_run_labeled_real_is_rejected() -> None:
    entry = _good(execution_kind="real", notes="stub gateway 作答（offline）")
    with pytest.raises(SummaryError, match="不得冒充真实执行"):
        build_summary(AcceptanceMatrix(entries=(entry,)))


def test_a_critical_amount_failure_cannot_hide_behind_the_average() -> None:
    """关键金额失败 + 平均分达标 → 摘要拒绝生成，不许用均分掩盖。"""
    critical_fail = _good(
        item_id="AC01",
        status="fail",
        critical=("amount",),
        notes="跨期退款金额断言失败",
    )
    healthy = _good(item_id="AC99", counts={"collected": 30, "passed": 30, "failed": 0, "skipped": 0})
    with pytest.raises(SummaryError, match="关键面硬失败"):
        build_summary(
            AcceptanceMatrix(
                entries=(critical_fail, healthy),
                claimed_score=0.95,
                pass_threshold=0.9,
            )
        )

    # 同样输入不声称达标分数 → 如实生成 fail 摘要（拒绝的只是"掩盖"）
    summary = build_summary(AcceptanceMatrix(entries=(critical_fail, healthy)))
    assert summary.overall == "fail"
    assert summary.totals["fail"] == 1


def test_a_pass_with_missing_dependencies_is_rejected() -> None:
    entry = _good(item_id="AC09", dependencies=("db-service",))
    with pytest.raises(SummaryError, match="依赖缺失"):
        build_summary(AcceptanceMatrix(entries=(entry,), available_dependencies=frozenset()))

    # 前置项自己也是 pass 才算满足
    dep = _good(item_id="db-service")
    ok = build_summary(
        AcceptanceMatrix(entries=(entry, dep), available_dependencies=frozenset())
    )
    assert ok.overall == "pass"


# ---------------------------------------------------------------------------
# 正向：NOT RUN 投影、历史成绩分列、渲染只用摘要数字
# ---------------------------------------------------------------------------


def test_incomplete_metadata_is_listed_as_not_run_not_pass() -> None:
    entry = _good(item_id="AC19", run_at="", exit_code=None)
    summary = build_summary(AcceptanceMatrix(entries=(entry,)))
    assert summary.totals["not_run"] == 1
    assert summary.totals["pass"] == 0
    row = summary.items[0]
    assert row["status"] == "not_run"
    assert "metadata 不全" in row["notes"]
    assert summary.demoted_to_not_run == ("AC19",)
    assert summary.overall == "incomplete"


def test_dated_historical_scores_are_kept_separate_from_todays_numbers() -> None:
    entries = (
        _good(
            item_id="AC23",
            score=1.0,
            score_numerator=40,
            score_denominator=40,
            suite="legacy-rag-40",
            run_at="2026-10-24",
        ),
        _good(
            item_id="AC23-b",
            suite="rag-holdout-52",
            score=0.94,
            score_numerator=49,
            score_denominator=52,
            run_at="2026-11-08",
        ),
    )
    summary = build_summary(AcceptanceMatrix(entries=entries))
    assert len(summary.historical_scores) == 2
    suites = {(h["suite"], h["run_at"]) for h in summary.historical_scores}
    assert suites == {("legacy-rag-40", "2026-10-24"), ("rag-holdout-52", "2026-11-08")}

    md = render_acceptance_markdown(summary)
    assert "2026-10-24" in md and "2026-11-08" in md
    assert "仅存档引用" in md, "历史成绩必须标明不是今日成绩"


def test_markdown_and_facts_only_carry_numbers_from_the_summary() -> None:
    entry = _good(
        item_id="AC14",
        counts={"collected": 11, "passed": 11, "failed": 0, "skipped": 0},
        critical=("version",),
    )
    summary = build_summary(AcceptanceMatrix(entries=(entry,)))
    md = render_acceptance_markdown(
        summary,
        not_implemented={"AC20": "M1/M2 未实施"},
        notes=["Playwright 无服务：NOT RUN"],
    )
    assert "AC14" in md and "pass" in md
    assert "AC20" in md and "未实施" in md
    assert "NOT RUN" in md

    doc = json.loads(facts_document(summary))
    assert doc["overall"] == "pass"
    assert doc["totals"]["pass"] == 1
    assert doc["items"][0]["exit_code"] == 0
    assert "2026-11-09" == doc["items"][0]["run_at"]
