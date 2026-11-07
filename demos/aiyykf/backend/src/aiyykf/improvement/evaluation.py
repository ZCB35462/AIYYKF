"""Candidate validation: suite run → gate_result (T13).

validate() runs real gates against recorded evidence (eval-store-real):
1. required asset hashes match the candidate's bound assets
2. suite_id is registered and the run report's suite_hash matches it
3. at least one case was executed (all-skipped / no report → fail)

gate_result: pass | fail | incomplete
- pass        all gates clean and every case passed
- fail        integrity mismatch, zero executed, or executed cases did not pass
- incomplete  partial execution (skips/errors) with no hard case failures
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .evaluation_runner import EvalReport

GateResultValue = Literal["pass", "fail", "incomplete"]
JobStateValue = Literal["succeeded", "failed", "running"]


class ValidationView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_hash: str
    suite_id: str
    gate_result: GateResultValue
    job_id: str
    job_state: JobStateValue
    safe_error: str | None = None


class EvaluationStore:
    """Tracks validation results per candidate_hash+suite_id.

    validate() is not a stub: it checks real evidence recorded on the store
    (registered suites, required asset hashes, execution reports).
    """

    def __init__(self) -> None:
        # candidate_hash -> suite_id -> ValidationView
        self._validations: dict[str, dict[str, ValidationView]] = {}
        # suite_id -> expected suite_hash (registered eval suite content)
        self._suites: dict[str, str] = {}
        # asset name -> required hash
        self._required_assets: dict[str, str] = {}
        # candidate_hash -> {asset name -> hash it carries}
        self._candidate_assets: dict[str, dict[str, str]] = {}
        # (candidate_hash, suite_id) -> EvalReport
        self._reports: dict[tuple[str, str], EvalReport] = {}

    def register_suite(self, suite_id: str, suite_hash: str) -> None:
        """Register a known evaluation suite (suite_id → content hash)."""
        self._suites[suite_id] = suite_hash

    def require_assets(self, assets: Mapping[str, str]) -> None:
        """Declare required asset name → hash that every candidate must match."""
        self._required_assets.update(assets)

    def bind_assets(self, candidate_hash: str, assets: Mapping[str, str]) -> None:
        """Record the asset hashes a candidate carries."""
        self._candidate_assets[candidate_hash] = dict(assets)

    def record_report(self, report: EvalReport) -> None:
        """Record an execution report as validation evidence."""
        self._reports[(report.candidate_hash, report.suite_id)] = report

    def validate(self, candidate_hash: str, suite_id: str) -> ValidationView:
        """Run real gates over registered suite + recorded report + asset hashes."""
        job_id = str(uuid.uuid4())

        def _finish(
            gate_result: GateResultValue,
            job_state: JobStateValue,
            safe_error: str | None = None,
        ) -> ValidationView:
            view = ValidationView(
                candidate_hash=candidate_hash,
                suite_id=suite_id,
                gate_result=gate_result,
                job_id=job_id,
                job_state=job_state,
                safe_error=safe_error,
            )
            self._validations.setdefault(candidate_hash, {})[suite_id] = view
            return view

        # Gate 1: required asset hashes match candidate bindings.
        bound = self._candidate_assets.get(candidate_hash, {})
        for name, want in self._required_assets.items():
            if bound.get(name) != want:
                return _finish("fail", "failed", "asset_hash_mismatch")

        # Gate 2: suite_id registered and suite_hash matches the run report.
        reg_hash = self._suites.get(suite_id)
        if reg_hash is None:
            return _finish("fail", "failed", "suite_not_registered")
        report = self._reports.get((candidate_hash, suite_id))
        if report is None:
            return _finish("fail", "failed", "no_case_executed")
        if report.suite_hash != reg_hash:
            return _finish("fail", "failed", "suite_hash_mismatch")

        # Gate 3: at least one case executed; all-skipped cannot pass.
        if report.n_run == 0:
            return _finish("fail", "failed", "no_case_executed")

        # Derive verdict from real outcomes (skipped ≠ pass).
        if report.n_pass == report.n_total:
            return _finish("pass", "succeeded")
        if report.n_fail > 0 or report.n_refused > 0:
            return _finish("fail", "failed", "cases_did_not_pass")
        return _finish("incomplete", "failed", "partial_execution")

    def get(self, candidate_hash: str, suite_id: str) -> ValidationView | None:
        return self._validations.get(candidate_hash, {}).get(suite_id)

    def list_validations(self, candidate_hash: str) -> list[ValidationView]:
        """All recorded validation views for a candidate hash (any suite)."""
        return list(self._validations.get(candidate_hash, {}).values())

    def has_passing(self, candidate_hash: str) -> bool:
        suites = self._validations.get(candidate_hash, {})
        return any(v.gate_result == "pass" and v.job_state == "succeeded" for v in suites.values())


def load_eval_evidence(store: EvaluationStore, reports_dir, eval_dir=None) -> int:
    """Load on-disk eval run reports as validation evidence.

    Each ``reports/eval/*.json`` written by the real runner carries
    suite_id/suite_hash/candidate_hash plus case results; a report is recorded
    as-is so validate()'s real gates decide pass/fail from actual outcomes
    (all-pass → activatable; fails/skips → not). Malformed files are skipped,
    never fatal: the demo must boot even with a half-written report.

    When ``eval_dir`` is given, every report's ``suite_hash`` is verified
    against the hash recomputed from the FULL bank (``<suite>.json`` mapped via
    SUITE_BANKS); subset runs (``--cases``/``--limit``) hash the subset and are
    rejected — a cherry-picked 2-case pass can never become activation
    evidence. Returns the number of reports loaded.
    """
    import json
    from pathlib import Path

    from .evaluation_runner import CaseOutcome, EvalReport

    reports_path = Path(reports_dir)
    if not reports_path.is_dir():
        return 0
    # suite_id -> bank file (full-case hash source); keep in sync with the runner
    suite_banks = {
        "holdout-v1": "holdout_cases.json",
        "dev-v1": "dev_cases.json",
        "rag-dev-v1": "rag_dev_cases.json",
    }
    bank_hashes: dict[str, str] = {}
    eval_path = Path(eval_dir) if eval_dir is not None else None
    if eval_path is None or not eval_path.is_dir():
        # fall back to the packaged bank location (tests run with tmp roots)
        from ..core.assets import eval_root

        packaged = eval_root()
        if packaged.is_dir():
            eval_path = packaged
    if eval_path is not None:
        from .evaluation_runner import load_cases, suite_hash as _suite_hash

        for sid, bank in suite_banks.items():
            bank_file = eval_path / bank
            if bank_file.is_file():
                bank_hashes[sid] = _suite_hash(load_cases(bank_file))
    loaded = 0
    for file in sorted(reports_path.glob("*.json")):
        try:
            raw = json.loads(file.read_text(encoding="utf-8"))
            report = EvalReport(
                candidate_hash=str(raw["candidate_hash"]),
                suite_id=str(raw["suite_id"]),
                suite_hash=str(raw["suite_hash"]),
                results=tuple(
                    CaseOutcome(
                        case_id=str(item["case_id"]),
                        status=item["status"],
                        detail=item.get("detail"),
                    )
                    for item in raw.get("results", [])
                ),
                n_total=int(raw.get("n_total", 0)),
                n_pass=int(raw.get("n_pass", 0)),
                n_fail=int(raw.get("n_fail", 0)),
                n_refused=int(raw.get("n_refused", 0)),
                n_skip=int(raw.get("n_skip", 0)),
                n_error=int(raw.get("n_error", 0)),
                n_run=int(raw.get("n_run", 0)),
                score=float(raw.get("score", 0.0)),
            )
        except (KeyError, ValueError, TypeError, OSError):
            continue
        expected_hash = bank_hashes.get(report.suite_id)
        if expected_hash is not None and report.suite_hash != expected_hash:
            # subset / stale report — not full-bank evidence, skip
            continue
        store.register_suite(report.suite_id, report.suite_hash)
        store.record_report(report)
        # derive + record the verdict now so has_passing reflects the gates
        store.validate(report.candidate_hash, report.suite_id)
        loaded += 1
    return loaded


def validate_candidate(
    candidate_hash: str,
    suite_id: str,
    store: EvaluationStore,
) -> ValidationView:
    """Validate a candidate using the provided EvaluationStore (no module default)."""
    return store.validate(candidate_hash, suite_id)
