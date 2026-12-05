import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "scripts/run_production_pilot.py"
SUITE = ROOT / "eval/workspace_acceptance_v2_production.json"


def _module():
    spec = importlib.util.spec_from_file_location("production_pilot", RUNNER)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def test_production_suite_is_pre_registered_and_keeps_the_pilot_small():
    suite = json.loads(SUITE.read_text(encoding="utf-8"))
    assert suite["status"] == "preregistered_production_acceptance_not_holdout"
    assert suite["pilot"] == ["A01", "K01", "N01"]
    assert len(suite["cases"]) == 29
    counts = {}
    for case in suite["cases"]:
        counts[case["kind"]] = counts.get(case["kind"], 0) + 1
    assert counts == {"amount": 12, "policy": 7, "follow_up": 2, "refusal": 5, "boundary": 3}


def test_production_amount_oracle_requires_period_filter_and_exact_cents():
    runner = _module()
    case = {
        "id": "A09",
        "kind": "amount",
        "expected": {
            "metric": "M01",
            "start": "2026-02-01",
            "end": "2026-03-01",
            "cent": 8000000,
            "channel": "online",
        },
    }
    good = {
        "state": "completed",
        "facts": {"totals": {"M01": 8000000}},
        "query_spec": {
            "period": {"start": "2026-02-01", "end": "2026-03-01"},
            "filters": [{"field": "channel", "value": "online"}],
        },
    }
    assert runner.automatic_check(case, 200, good, {})["passed"]
    missing_filter = {**good, "query_spec": {**good["query_spec"], "filters": []}}
    assert not runner.automatic_check(case, 200, missing_filter, {})["passed"]
    wrong_cent = {**good, "facts": {"totals": {"M01": 8000001}}}
    assert not runner.automatic_check(case, 200, wrong_cent, {})["passed"]


def test_production_policy_oracle_requires_version_and_anchor():
    runner = _module()
    docs = {
        "ZSK-FIN-013@v1.4": SimpleNamespace(
            body="单笔 ≤ ¥3000 由部门负责人审批；> ¥3000 须财务部会签并报分管副总。"
        )
    }
    case = {
        "id": "K01",
        "kind": "policy",
        "expected": {
            "version": "ZSK-FIN-013@v1.4",
            "anchors": ["单笔 ≤ ¥3000 由部门负责人审批", "> ¥3000 须财务部会签并报分管副总"],
        },
        "forbidden": ["无需财务会签"],
    }
    good = {
        "mode": "answered",
        "answer": "超过3000元须财务部会签。",
        "citations": [{"version_id": "ZSK-FIN-013@v1.4", "snippet": "单笔 ≤ ¥3000"}],
    }
    assert runner.automatic_check(case, 200, good, docs)["passed"]
    wrong_version = {
        **good,
        "citations": [{"version_id": "ZSK-FIN-013@v1.3", "snippet": "单笔 ≤ ¥3000"}],
    }
    assert not runner.automatic_check(case, 200, wrong_version, docs)["passed"]
    forbidden = {**good, "answer": "无需财务会签。"}
    assert not runner.automatic_check(case, 200, forbidden, docs)["passed"]


def test_production_personal_refusal_contract_is_exact():
    runner = _module()
    case = {
        "id": "N01",
        "kind": "refusal",
        "expected": {
            "state": "needs_clarification",
            "code": "PERSONAL_AMOUNT_UNAVAILABLE",
            "must_include": "无法计算你的个人金额",
        },
        "forbidden": ["报销金额为"],
    }
    good = {
        "state": "needs_clarification",
        "error_code": "PERSONAL_AMOUNT_UNAVAILABLE",
        "answer": "当前尚未接入个人报销，无法计算你的个人金额。",
    }
    assert runner.automatic_check(case, 200, good, {})["passed"]
    wrong = {**good, "error_code": "UNSUPPORTED_BUSINESS_FACT"}
    assert not runner.automatic_check(case, 200, wrong, {})["passed"]


def test_execution_identity_allows_only_real_answers_or_server_refusals():
    runner = _module()
    assert runner.execution_ok({"kind": "amount"}, {"execution_kind": "real"})
    assert not runner.execution_ok({"kind": "amount"}, {"execution_kind": "not_run"})
    assert not runner.execution_ok({"kind": "amount"}, {"execution_kind": "test-double"})
    assert runner.execution_ok({"kind": "refusal"}, {"execution_kind": "not_run"})
    assert runner.execution_ok({"kind": "boundary"}, {"execution_kind": "not_run"})


def test_network_call_total_is_summed_across_cases():
    runner = _module()
    records = [
        {"id": "A01", "network_calls": 3},
        {"id": "K01", "network_calls": 1},
        {"id": "N01", "network_calls": 0},
    ]
    assert runner.total_network_calls(records) == 4


def test_production_real_mode_requires_confirmation_before_snapshot_access(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            "--real",
            "--snapshot",
            str(tmp_path / "missing-snapshot"),
            "--output-dir",
            str(tmp_path / "out"),
        ],
        capture_output=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert b"explicit price confirmation" in result.stderr
    assert not (tmp_path / "out").exists()
