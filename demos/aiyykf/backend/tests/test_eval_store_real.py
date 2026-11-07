"""EvaluationStore.validate() real gates (eval-store-real): not an always-pass stub.

Gates:
1. required asset hashes match candidate bindings
2. suite_id registered and report suite_hash matches
3. at least one case executed; all-skipped → fail
gate_result: pass | fail | incomplete
"""

from __future__ import annotations

import pytest

from aiyykf.improvement.evaluation import (
    EvaluationStore,
    ValidationView,
    validate_candidate,
)
from aiyykf.improvement.evaluation_runner import (
    EvalCase,
    SkippedCase,
    exact_match_gate,
    run_suite,
    suite_hash,
)


def _case(cid: str = "c1", expected: str | None = "ok") -> EvalCase:
    return EvalCase(case_id=cid, question=f"q-{cid}", expected=expected)


def _passing_report(candidate_hash: str, suite_id: str, cases: list[EvalCase] | None = None):
    cases = cases or [_case()]
    return run_suite(
        cases,
        lambda p: "ok",
        exact_match_gate,
        candidate_hash=candidate_hash,
        suite_id=suite_id,
    )


# --- pass path: real evidence, not a stub ------------------------------------


def test_pass_when_suite_registered_assets_match_and_cases_executed() -> None:
    store = EvaluationStore()
    cases = [_case()]
    store.require_assets({"metrics-catalog": "cat-hash-1"})
    store.bind_assets("cand-1", {"metrics-catalog": "cat-hash-1"})
    store.register_suite("suite-a", suite_hash(cases))
    store.record_report(_passing_report("cand-1", "suite-a", cases))

    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "pass"
    assert v.job_state == "succeeded"
    assert v.safe_error is None
    assert v.candidate_hash == "cand-1"
    assert v.suite_id == "suite-a"
    assert store.has_passing("cand-1") is True


def test_pass_without_required_assets_is_allowed() -> None:
    """No required assets → asset gate vacuously passes."""
    store = EvaluationStore()
    cases = [_case()]
    store.register_suite("suite-a", suite_hash(cases))
    store.record_report(_passing_report("cand-1", "suite-a", cases))
    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "pass"


# --- fail path: suite missing ------------------------------------------------


def test_fail_when_suite_missing() -> None:
    store = EvaluationStore()
    store.record_report(_passing_report("cand-1", "unknown-suite"))
    v = store.validate("cand-1", "unknown-suite")
    assert v.gate_result == "fail"
    assert v.job_state == "failed"
    assert v.safe_error == "suite_not_registered"
    assert store.has_passing("cand-1") is False


# --- fail path: zero executed / all skipped ---------------------------------


def test_fail_when_zero_executed_all_skipped() -> None:
    """All skipped → zero executed → fail (skipped ≠ pass)."""
    store = EvaluationStore()
    cases = [_case("a"), _case("b")]
    store.register_suite("suite-a", suite_hash(cases))

    def invoke(prompt):
        raise SkippedCase("no budget")

    report = run_suite(
        cases, invoke, exact_match_gate, candidate_hash="cand-1", suite_id="suite-a"
    )
    assert report.n_run == 0
    store.record_report(report)

    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "fail"
    assert v.safe_error == "no_case_executed"
    assert store.has_passing("cand-1") is False


def test_fail_when_no_report_recorded() -> None:
    """Suite registered but nothing ran → zero executed → fail."""
    store = EvaluationStore()
    store.register_suite("suite-a", "hash-x")
    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "fail"
    assert v.safe_error == "no_case_executed"


# --- fail path: hash mismatch -----------------------------------------------


def test_fail_when_required_asset_hash_mismatch() -> None:
    store = EvaluationStore()
    cases = [_case()]
    store.require_assets({"metrics-catalog": "cat-hash-1"})
    store.bind_assets("cand-1", {"metrics-catalog": "cat-hash-TAMPERED"})
    store.register_suite("suite-a", suite_hash(cases))
    store.record_report(_passing_report("cand-1", "suite-a", cases))

    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "fail"
    assert v.safe_error == "asset_hash_mismatch"
    assert store.has_passing("cand-1") is False


def test_fail_when_required_asset_missing_from_candidate() -> None:
    store = EvaluationStore()
    cases = [_case()]
    store.require_assets({"metrics-catalog": "cat-hash-1"})
    store.bind_assets("cand-1", {})  # required asset not bound
    store.register_suite("suite-a", suite_hash(cases))
    store.record_report(_passing_report("cand-1", "suite-a", cases))

    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "fail"
    assert v.safe_error == "asset_hash_mismatch"


def test_fail_when_suite_hash_mismatch() -> None:
    """Registered suite_hash must match the report's suite_hash (no score reuse)."""
    store = EvaluationStore()
    cases = [_case()]
    store.register_suite("suite-a", "hash-FROM-OTHER-CASES")
    store.record_report(_passing_report("cand-1", "suite-a", cases))

    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "fail"
    assert v.safe_error == "suite_hash_mismatch"
    assert store.has_passing("cand-1") is False


# --- fail path: executed cases did not pass ---------------------------------


def test_fail_when_cases_were_answered_wrong() -> None:
    store = EvaluationStore()
    cases = [_case()]
    store.register_suite("suite-a", suite_hash(cases))
    report = run_suite(
        cases,
        lambda p: "WRONG",
        exact_match_gate,
        candidate_hash="cand-1",
        suite_id="suite-a",
    )
    store.record_report(report)

    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "fail"
    assert v.safe_error == "cases_did_not_pass"
    assert store.has_passing("cand-1") is False


# --- incomplete: partial execution ------------------------------------------


def test_incomplete_when_some_cases_skipped() -> None:
    """One case ran and passed, one skipped → incomplete (not pass, not hard fail)."""
    store = EvaluationStore()
    cases = [_case("a"), _case("b")]
    store.register_suite("suite-a", suite_hash(cases))

    def invoke(prompt):
        if prompt.case_id == "b":
            raise SkippedCase("not run")
        return "ok"

    report = run_suite(
        cases, invoke, exact_match_gate, candidate_hash="cand-1", suite_id="suite-a"
    )
    assert report.n_run == 1 and report.n_skip == 1
    store.record_report(report)

    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "incomplete"
    assert store.has_passing("cand-1") is False


def test_incomplete_when_errors_block_full_execution() -> None:
    store = EvaluationStore()
    cases = [_case("a"), _case("b")]
    store.register_suite("suite-a", suite_hash(cases))

    def invoke(prompt):
        if prompt.case_id == "b":
            raise RuntimeError("boom")
        return "ok"

    report = run_suite(
        cases, invoke, exact_match_gate, candidate_hash="cand-1", suite_id="suite-a"
    )
    assert report.n_error == 1
    store.record_report(report)

    v = store.validate("cand-1", "suite-a")
    assert v.gate_result == "incomplete"


# --- compatibility: ValidationView fields unchanged --------------------------


def test_validation_view_fields_unchanged() -> None:
    v = ValidationView(
        candidate_hash="h",
        suite_id="s",
        gate_result="pass",
        job_id="j",
        job_state="succeeded",
    )
    assert set(v.model_fields) == {
        "candidate_hash",
        "suite_id",
        "gate_result",
        "job_id",
        "job_state",
        "safe_error",
    }
    assert v.safe_error is None
    # gate_result now admits incomplete; pass/fail still legal
    assert ValidationView(
        candidate_hash="h",
        suite_id="s",
        gate_result="incomplete",
        job_id="j",
        job_state="failed",
    ).gate_result == "incomplete"


def test_validate_candidate_delegates_to_store() -> None:
    store = EvaluationStore()
    cases = [_case()]
    store.register_suite("suite-x", suite_hash(cases))
    store.record_report(_passing_report("cand-9", "suite-x", cases))
    v = validate_candidate("cand-9", "suite-x", store=store)
    assert v.gate_result == "pass"
    assert store.get("cand-9", "suite-x") == v


def test_validation_recorded_per_candidate_and_suite() -> None:
    store = EvaluationStore()
    cases = [_case()]
    store.register_suite("suite-a", suite_hash(cases))
    store.record_report(_passing_report("cand-1", "suite-a", cases))
    store.validate("cand-1", "suite-a")

    assert store.has_passing("cand-1") is True
    assert store.has_passing("cand-2") is False
    assert store.get("cand-1", "suite-a") is not None
    assert store.get("cand-1", "other-suite") is None
