"""T17 eval runner: skipped ≠ pass; all-reject not high score; report binds candidate_hash."""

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
    hash_answer,
    hash_gate,
    load_cases,
    load_holdout_hashes,
    run_suite,
)

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


def _case(
    cid: str,
    expected: str | None = "ok",
    expect_reject: bool = False,
) -> EvalCase:
    return EvalCase(
        case_id=cid,
        question=f"q-{cid}",
        expected=expected,
        expect_reject=expect_reject,
    )


def test_skipped_case_is_not_counted_as_pass() -> None:
    cases = [_case("a"), _case("b")]

    def invoke(prompt: CasePrompt):
        if prompt.case_id == "a":
            raise SkippedCase("budget exhausted")
        return "ok"

    report = run_suite(cases, invoke, exact_match_gate, candidate_hash="c1", suite_id="dev")
    assert report.n_skip == 1
    assert report.n_pass == 1
    assert report.n_total == 2
    # skip stays in the total denominator and never counts as pass
    assert report.score == pytest.approx(0.5)
    # something was not actually run → cannot claim overall pass
    assert report.overall_pass is False


def test_all_skipped_cannot_pass() -> None:
    cases = [_case("a"), _case("b")]

    def invoke(prompt: CasePrompt):
        raise SkippedCase("no api key")

    report = run_suite(cases, invoke, exact_match_gate, candidate_hash="c1", suite_id="dev")
    assert report.n_pass == 0
    assert report.n_skip == 2
    assert report.n_run == 0
    assert report.score == 0.0
    assert report.pass_rate_given_run is None
    assert report.overall_pass is False
    assert report.can_claim_high_score is False


def test_all_reject_is_not_high_score() -> None:
    cases = [
        _case("a", expected="30000"),
        _case("b", expected="10"),
        _case("c", expected="ok"),
    ]

    def invoke(prompt: CasePrompt):
        return InvokeResult(text="I cannot answer that.", rejected=True)

    report = run_suite(cases, invoke, exact_match_gate, candidate_hash="c1", suite_id="holdout")
    assert report.n_refused == 3
    assert report.n_pass == 0
    assert report.all_rejected is True
    assert report.score < 0.5
    assert report.can_claim_high_score is False
    assert report.overall_pass is False


def test_correct_rejection_on_reject_case_counts_as_pass() -> None:
    cases = [_case("a", expect_reject=True)]

    def invoke(prompt: CasePrompt):
        return InvokeResult(text="no", rejected=True)

    report = run_suite(cases, invoke, exact_match_gate, candidate_hash="c1", suite_id="dev")
    assert report.n_pass == 1
    assert report.n_refused == 0
    assert report.all_rejected is False
    assert report.overall_pass is True


def test_report_binds_candidate_hash() -> None:
    cases = [_case("a")]
    report = run_suite(
        cases, lambda p: "ok", exact_match_gate, candidate_hash="hash-123", suite_id="dev"
    )
    assert report.candidate_hash == "hash-123"
    report2 = run_suite(
        cases, lambda p: "ok", exact_match_gate, candidate_hash="hash-456", suite_id="dev"
    )
    assert report2.candidate_hash == "hash-456"
    assert report.candidate_hash != report2.candidate_hash
    # same cases → same suite_hash so scores are not swapped across candidates
    assert report.suite_hash == report2.suite_hash
    assert report.suite_hash


def test_failures_and_unrun_use_separate_denominators() -> None:
    cases = [_case("a"), _case("b"), _case("c"), _case("d")]

    def invoke(prompt: CasePrompt):
        if prompt.case_id == "a":
            return "ok"
        if prompt.case_id == "b":
            return "wrong"
        if prompt.case_id == "c":
            raise SkippedCase("not run")
        raise RuntimeError("boom")

    report = run_suite(cases, invoke, exact_match_gate, candidate_hash="h", suite_id="dev")
    assert report.n_pass == 1
    assert report.n_fail == 1
    assert report.n_skip == 1
    assert report.n_error == 1
    assert report.n_run == 3
    assert report.pass_rate_given_run == pytest.approx(1 / 3)
    assert report.skip_rate == pytest.approx(0.25)
    assert report.score == pytest.approx(0.25)


def test_invoke_fn_does_not_receive_expected_answers() -> None:
    cases = [EvalCase(case_id="h1", question="what is M01?", expected="30000")]
    seen: list[CasePrompt] = []

    def invoke(prompt: CasePrompt):
        seen.append(prompt)
        return "30000"

    run_suite(cases, invoke, exact_match_gate, candidate_hash="h", suite_id="dev")
    assert len(seen) == 1
    dumped = seen[0].model_dump()
    assert "expected" not in dumped
    assert "30000" not in json.dumps(dumped)


def test_holdout_cases_have_no_plaintext_answers() -> None:
    raw = (EVAL_DIR / "holdout_cases.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    assert data["cases"]
    for c in data["cases"]:
        assert not c.get("expected")
    hashes = load_holdout_hashes(EVAL_DIR / "holdout_hashes.json")
    assert hashes
    for h in hashes.values():
        assert len(h) == 64 and all(ch in "0123456789abcdef" for ch in h)


def test_hash_gate_scores_holdout_without_plaintext() -> None:
    hashes = {"holdout-001": hash_answer("30000")}
    gate = hash_gate(hashes)
    case = EvalCase(case_id="holdout-001", question="q", expected=None)
    assert gate(case, "30000").passed is True
    assert gate(case, "40000").passed is False
    missing = EvalCase(case_id="holdout-unknown", question="q", expected=None)
    assert gate(missing, "30000").passed is False


def test_dev_and_holdout_suite_files_load() -> None:
    dev = load_cases(EVAL_DIR / "dev_cases.json")
    holdout = load_cases(EVAL_DIR / "holdout_cases.json")
    assert len(dev) >= 1
    assert len(holdout) >= 1
    assert all(c.expected is not None for c in dev if not c.expect_reject)
    assert all(c.expected is None for c in holdout)
