"""Boot-time eval evidence: reports/eval/*.json feed the runtime EvaluationStore.

Previously the running app never recorded any evidence — validate() had real
gates but nothing to gate on, so activation was evidence-free (matrix called
it a demo stub). Now create_app loads on-disk reports of REAL runs: a
candidate whose suites all pass on disk becomes activatable; failed/partial
suites do not. Restart keeps the evidence (it is re-read from disk).
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.improvement.evaluation import EvaluationStore
from aiyykf.main import create_app


_REPO_EVAL = Path(__file__).resolve().parents[2] / "eval"


def _full_bank_hash() -> str:
    from aiyykf.improvement.evaluation_runner import load_cases, suite_hash

    return suite_hash(load_cases(_REPO_EVAL / "dev_cases.json"))


def _write_report(reports_dir: Path, name: str, **overrides) -> None:
    report = {
        "suite_id": "dev-v1",
        "suite_hash": _full_bank_hash(),
        "candidate_hash": "real:deepseek-flash",
        "profile": "real",
        "results": [
            {"case_id": "dev-001", "status": "pass", "detail": None},
            {"case_id": "dev-002", "status": "pass", "detail": None},
        ],
        "n_total": 2,
        "n_pass": 2,
        "n_fail": 0,
        "n_refused": 0,
        "n_skip": 0,
        "n_error": 0,
        "n_run": 2,
        "score": 1.0,
    }
    report.update(overrides)
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / name).write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def _app_with_reports(tmp_path, **overrides):
    _write_report(tmp_path / "reports" / "eval", "dev-run.json", **overrides)
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    return app


def test_boot_loads_passing_report_as_activatable_evidence(tmp_path):
    app = _app_with_reports(tmp_path)
    store: EvaluationStore = app.state.evaluation_store
    view = store.validate("real:deepseek-flash", "dev-v1")
    assert view.gate_result == "pass" and view.job_state == "succeeded"
    assert store.has_passing("real:deepseek-flash") is True


def test_failed_report_is_not_activatable(tmp_path):
    app = _app_with_reports(
        tmp_path,
        results=[
            {"case_id": "dev-001", "status": "pass", "detail": None},
            {"case_id": "dev-002", "status": "fail", "detail": "x"},
        ],
        n_pass=1,
        n_fail=1,
        score=0.5,
    )
    store: EvaluationStore = app.state.evaluation_store
    view = store.validate("real:deepseek-flash", "dev-v1")
    assert view.gate_result == "fail"
    assert store.has_passing("real:deepseek-flash") is False


def test_all_skipped_report_is_not_activatable(tmp_path):
    app = _app_with_reports(
        tmp_path,
        results=[{"case_id": "dev-001", "status": "skip", "detail": "not_run"}],
        n_pass=0,
        n_skip=1,
        n_run=0,
        score=0.0,
    )
    store: EvaluationStore = app.state.evaluation_store
    view = store.validate("real:deepseek-flash", "dev-v1")
    assert view.gate_result == "fail"
    assert store.has_passing("real:deepseek-flash") is False


def test_activation_end_to_end_with_real_evidence(tmp_path):
    app = _app_with_reports(tmp_path)
    with TestClient(app) as client:
        r = client.post(
            "/api/auth/login",
            json={"username": "permission_admin", "password": "demo-admin"},
        )
        csrf = r.json()["csrf_token"]
        resp = client.post(
            "/api/admin/config/activate",
            headers={"X-CSRF-Token": csrf},
            json={
                "candidate_hash": "real:deepseek-flash",
                "expected_base_revision": 0,
            },
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["state"] == "active"


def test_missing_reports_dir_is_tolerated(tmp_path):
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)  # no reports dir at all
    assert app.state.evaluation_store.has_passing("anything") is False


def test_subset_report_with_foreign_suite_hash_is_not_loaded(tmp_path):
    """Important-1 fix: a cherry-picked subset run (--cases/--limit) carries a
    suite_hash of the SUBSET, not the full bank; it must not become activation
    evidence. The loader verifies each report's suite_hash against the full
    bank computed from eval/<suite> cases before recording."""
    # full bank for dev-v1 exists in the repo eval dir; craft a report whose
    # suite_hash matches a 2-case subset instead of the full bank
    _write_report(
        tmp_path / "reports" / "eval",
        "holdout-run-fix.json",
        suite_id="dev-v1",
        candidate_hash="real:deepseek-flash",
        suite_hash="b" * 64,  # not the full-bank hash
    )
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    ev: EvaluationStore = app.state.evaluation_store
    assert ev.has_passing("real:deepseek-flash") is False
    # and a report WITH the correct full-bank hash still loads
    from aiyykf.improvement.evaluation_runner import load_cases, suite_hash
    from pathlib import Path as P

    full_hash = suite_hash(load_cases(P(__file__).resolve().parents[2] / "eval" / "dev_cases.json"))
    _write_report(
        tmp_path / "reports" / "eval",
        "dev-run.json",
        suite_hash=full_hash,
    )
    from aiyykf.improvement.evaluation import load_eval_evidence

    load_eval_evidence(ev, tmp_path / "reports" / "eval", P(__file__).resolve().parents[2] / "eval")
    assert ev.has_passing("real:deepseek-flash") is True
