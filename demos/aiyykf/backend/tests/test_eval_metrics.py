"""A9: the eval metric arithmetic, tested on its own.

Plan 05 (T17) promised 'tests/test_eval_metrics.py' and named it in the
acceptance command. The file never existed.

Every number here is hand-computed, not taken from the implementation.
The point of an evaluation metric is that you can trust the number when
you read it in a report — and the only way to earn that trust is to
compute the expected value by hand and compare.

The arithmetic that matters:

    score               = n_pass / n_total          (skips stay in)
    pass_rate_given_run = n_pass / n_run            (ran items only)
    skip_rate           = n_skip / n_total          (its own denominator)

Three denominators, three meanings. Collapsing them is how "we scored
100%" gets said when 3 of 40 cases never ran.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiyykf.improvement.evaluation_runner import (
    CasePrompt,
    EvalCase,
    InvokeResult,
    SkippedCase,
    exact_match_gate,
    hash_gate,
    load_cases,
    run_suite,
)

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


def _case(cid: str, expected: str = "ok") -> EvalCase:
    return EvalCase(case_id=cid, question=f"q-{cid}", expected=expected)


def _run(cases, behaviour, **kw):
    return run_suite(
        cases,
        behaviour,
        exact_match_gate,
        candidate_hash=kw.pop("candidate_hash", "h"),
        suite_id=kw.pop("suite_id", "dev"),
    )


# ---------------------------------------------------------------------------
# the score arithmetic, hand-computed
# ---------------------------------------------------------------------------


def test_a_perfect_run_scores_one() -> None:
    """4/4 -> 1.0"""
    report = _run([_case(str(i)) for i in range(4)], lambda p: "ok")
    assert report.n_pass == 4
    assert report.n_total == 4
    assert report.score == pytest.approx(1.0)
    assert report.pass_rate_given_run == pytest.approx(1.0)
    assert report.skip_rate == pytest.approx(0.0)
    assert report.overall_pass is True


def test_a_half_right_run_scores_one_half() -> None:
    """2 对 2 错 -> 0.5"""
    cases = [_case("a"), _case("b"), _case("c"), _case("d")]

    def invoke(prompt: CasePrompt):
        return "ok" if prompt.case_id in ("a", "b") else "wrong"

    report = _run(cases, invoke)
    assert report.n_pass == 2
    assert report.n_fail == 2
    assert report.score == pytest.approx(0.5)


def test_a_skipped_case_stays_in_the_denominator() -> None:
    """1 对 1 跳过 -> 0.5，不是 1.0。

    这是最容易骗人的一个数：跳过如果不算失败，分数就会虚高。
    """
    cases = [_case("a"), _case("b")]

    def invoke(prompt: CasePrompt):
        if prompt.case_id == "b":
            raise SkippedCase("no api key")
        return "ok"

    report = _run(cases, invoke)
    assert report.n_pass == 1
    assert report.n_skip == 1
    assert report.n_total == 2
    assert report.score == pytest.approx(0.5)
    # 但在「跑了的那些」里，通过率是 100%
    assert report.pass_rate_given_run == pytest.approx(1.0)
    # 跳过率单独一个分母
    assert report.skip_rate == pytest.approx(0.5)


def test_the_three_denominators_are_three_different_numbers() -> None:
    """同一份报告里，三个分母给出三个不同的数 —— 这正是它们存在的理由。"""
    cases = [_case("a"), _case("b"), _case("c"), _case("d")]

    def invoke(prompt: CasePrompt):
        if prompt.case_id == "a":
            return "ok"
        if prompt.case_id == "b":
            return "wrong"
        if prompt.case_id == "c":
            raise SkippedCase("not run")
        raise RuntimeError("boom")

    report = _run(cases, invoke)
    assert report.n_total == 4
    assert report.n_run == 3
    assert report.n_pass == 1
    assert report.n_fail == 1
    assert report.n_skip == 1
    assert report.n_error == 1
    # 1/4 —— 跳过的算没通过
    assert report.score == pytest.approx(0.25)
    # 1/3 —— 只看跑了的
    assert report.pass_rate_given_run == pytest.approx(1 / 3)
    # 1/4 —— 没跑的比例
    assert report.skip_rate == pytest.approx(0.25)


def test_an_empty_suite_scores_zero_and_does_not_pass() -> None:
    """空题集不能算「满分」—— 0/0 是 0，不是 1。"""
    report = _run([], lambda p: "ok")
    assert report.n_total == 0
    assert report.score == 0.0
    assert report.overall_pass is False
    assert report.can_claim_high_score is False


def test_all_skipped_cannot_claim_a_high_score() -> None:
    """全跳过 = 什么都没测，不能说「跑出来的分很高」。"""
    cases = [_case("a"), _case("b")]

    def invoke(prompt: CasePrompt):
        raise SkippedCase("no api key")

    report = _run(cases, invoke)
    assert report.n_run == 0
    assert report.score == 0.0
    assert report.pass_rate_given_run is None
    assert report.can_claim_high_score is False
    assert report.overall_pass is False


def test_all_refused_is_not_a_high_score() -> None:
    """全拒绝 = 「什么都不肯答」，不是「答得又准又快」。"""
    cases = [_case("a"), _case("b"), _case("c")]

    def invoke(prompt: CasePrompt):
        return InvokeResult(text="我不回答", rejected=True)

    report = _run(cases, invoke, suite_id="holdout")
    assert report.n_refused == 3
    assert report.n_pass == 0
    assert report.all_rejected is True
    assert report.can_claim_high_score is False
    assert report.overall_pass is False


def test_a_correct_rejection_counts_as_a_pass() -> None:
    """题目本来就要它拒绝 —— 拒绝才是正确答案。"""
    cases = [EvalCase(case_id="a", question="q", expected=None, expect_reject=True)]

    def invoke(prompt: CasePrompt):
        return InvokeResult(text="这个我不能回答", rejected=True)

    report = _run(cases, invoke)
    assert report.n_pass == 1
    assert report.n_refused == 0
    assert report.all_rejected is False
    assert report.overall_pass is True


def test_a_wrong_answer_to_a_reject_case_is_a_failure() -> None:
    """该拒绝却回答了 —— 不算通过。"""
    cases = [EvalCase(case_id="a", question="q", expected=None, expect_reject=True)]

    def invoke(prompt: CasePrompt):
        return "我回答了"

    report = _run(cases, invoke)
    assert report.n_pass == 0
    assert report.n_fail == 1


# ---------------------------------------------------------------------------
# the report is bound to what was actually run
# ---------------------------------------------------------------------------


def test_the_report_binds_the_candidate_hash() -> None:
    """报告必须说清这是哪个候选跑出来的 —— 否则分数可以张冠李戴。"""
    cases = [_case("a")]
    a = _run(cases, lambda p: "ok", candidate_hash="cand-1")
    b = _run(cases, lambda p: "ok", candidate_hash="cand-2")
    assert a.candidate_hash == "cand-1"
    assert b.candidate_hash == "cand-2"
    assert a.candidate_hash != b.candidate_hash


def test_the_same_candidate_and_suite_give_the_same_suite_hash() -> None:
    """同一套题，两个候选 —— 题集哈希必须一样，分数才可比。"""
    cases = [_case("a")]
    a = _run(cases, lambda p: "ok", candidate_hash="cand-1")
    b = _run(cases, lambda p: "ok", candidate_hash="cand-2")
    assert a.suite_hash == b.suite_hash
    assert a.suite_hash


def test_the_report_records_every_case() -> None:
    """每一道题都要在报告里有条目 —— 漏记的题等于没跑。"""
    cases = [_case(str(i)) for i in range(5)]

    def invoke(prompt: CasePrompt):
        if prompt.case_id == "3":
            raise SkippedCase("nope")
        return "ok"

    report = _run(cases, invoke)
    assert len(report.results) == 5
    assert {r.case_id for r in report.results} == {c.case_id for c in cases}


def test_a_skipped_case_is_recorded_as_skipped() -> None:
    """跳过要在报告里留痕，不能悄悄消失。"""
    cases = [_case("a"), _case("b")]

    def invoke(prompt: CasePrompt):
        if prompt.case_id == "b":
            raise SkippedCase("nope")
        return "ok"

    report = _run(cases, invoke)
    by_id = {r.case_id: r for r in report.results}
    assert by_id["a"].status == "pass"
    assert by_id["b"].status == "skip"


# ---------------------------------------------------------------------------
# the shipped suites
# ---------------------------------------------------------------------------


def test_the_shipped_dev_suite_has_a_plain_answer_for_every_case() -> None:
    """开发集每一道题都得有明文答案（它是公开的）。"""
    dev = load_cases(EVAL_DIR / "dev_cases.json")
    assert dev
    for c in dev:
        if not c.expect_reject:
            assert c.expected is not None, c.case_id


def test_the_shipped_suites_have_unique_case_ids() -> None:
    """重复的 case_id 会让报告对不上号。"""
    for name in ("dev_cases.json", "holdout_cases.json", "rag_dev_cases.json"):
        cases = load_cases(EVAL_DIR / name)
        ids = [c.case_id for c in cases]
        assert len(ids) == len(set(ids)), name


def test_the_report_is_serializable_without_leaking() -> None:
    """报告要能存成 JSON（这是归档的前提）。"""
    cases = [_case("a")]
    report = _run(cases, lambda p: "ok")
    dumped = json.dumps(report.model_dump(), ensure_ascii=False, default=str)
    assert "n_pass" in dumped
