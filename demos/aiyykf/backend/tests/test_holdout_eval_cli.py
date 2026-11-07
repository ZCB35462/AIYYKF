"""holdout-real: CLI/config loading + report shape (not full 20-case model run)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]  # demos/aiyykf
SCRIPTS = ROOT / "scripts"
EVAL_DIR = ROOT / "eval"
REPORTS_DIR = ROOT / "reports" / "eval"

sys.path.insert(0, str(SCRIPTS))

from aiyykf.improvement.eval_suites import (  # noqa: E402
    HoldoutRunConfig,
    build_report,
    load_holdout_suite,
    resolve_profile,
)


# --- config / suite loading -------------------------------------------------


def test_load_holdout_suite_returns_cases_and_hashes() -> None:
    suite = load_holdout_suite(EVAL_DIR)
    assert suite.suite_id == "holdout-v1"
    assert len(suite.cases) >= 20
    assert suite.hashes
    # every non-reject case has a hash; reject cases do not
    answerable = {c.case_id for c in suite.cases if not c.expect_reject}
    reject_ids = {c.case_id for c in suite.cases if c.expect_reject}
    assert set(suite.hashes) == answerable
    assert not (set(suite.hashes) & reject_ids)


def test_load_holdout_suite_no_plaintext_expected() -> None:
    suite = load_holdout_suite(EVAL_DIR)
    for case in suite.cases:
        assert case.expected is None, f"{case.case_id} must not carry plaintext expected"


def test_holdout_run_config_defaults() -> None:
    cfg = HoldoutRunConfig()
    assert cfg.profile is None
    assert cfg.limit is None
    assert cfg.case_ids is None
    assert cfg.dry_run is False
    assert cfg.output_name == "holdout-run.json"


def test_holdout_run_config_with_options() -> None:
    cfg = HoldoutRunConfig(profile="stub", limit=2, case_ids=["holdout-001"], dry_run=True)
    assert cfg.profile == "stub"
    assert cfg.limit == 2
    assert cfg.case_ids == ["holdout-001"]
    assert cfg.dry_run is True


# --- profile resolution -----------------------------------------------------


def test_resolve_profile_dry_run_forces_stub() -> None:
    assert resolve_profile(HoldoutRunConfig(dry_run=True), has_api_key=True) == "stub"
    assert resolve_profile(HoldoutRunConfig(dry_run=True), has_api_key=False) == "stub"


def test_resolve_profile_no_key_no_dry_run_is_not_run() -> None:
    assert resolve_profile(HoldoutRunConfig(), has_api_key=False) == "not_run"


def test_resolve_profile_key_no_dry_run_is_real() -> None:
    assert resolve_profile(HoldoutRunConfig(), has_api_key=True) == "real"


def test_resolve_profile_explicit_stub_overrides_key() -> None:
    assert resolve_profile(HoldoutRunConfig(profile="stub"), has_api_key=True) == "stub"


# --- report shape -----------------------------------------------------------


def _fake_outcomes():
    from aiyykf.improvement.evaluation_runner import CaseOutcome

    return (
        CaseOutcome(case_id="holdout-001", status="pass"),
        CaseOutcome(case_id="holdout-002", status="fail", detail="hash mismatch"),
        CaseOutcome(case_id="holdout-003", status="error", detail="RuntimeError"),
    )


def test_build_report_no_plaintext_expected() -> None:
    suite = load_holdout_suite(EVAL_DIR)
    report = build_report(
        suite=suite,
        outcomes=_fake_outcomes(),
        profile="real",
        candidate_hash="cand-hash-1",
        suite_hash="suite-hash-1",
        model="deepseek-flash",
        base_url="https://api.deepseek.com",
    )
    blob = json.dumps(report, ensure_ascii=False)
    # no plaintext expected answers leaked
    assert "expected" not in blob.lower() or '"expected"' not in blob
    # reject-case questions must not leak expected (they have none anyway)
    for case in suite.cases:
        if case.expected:
            pytest.fail(f"case {case.case_id} has plaintext expected")


def test_build_report_profile_field() -> None:
    suite = load_holdout_suite(EVAL_DIR)
    for profile in ("real", "stub", "not_run"):
        report = build_report(
            suite=suite,
            outcomes=_fake_outcomes(),
            profile=profile,
            candidate_hash="c",
            suite_hash="s",
            model="m",
            base_url="b",
        )
        assert report["profile"] == profile


def test_build_report_counts_and_case_results() -> None:
    suite = load_holdout_suite(EVAL_DIR)
    report = build_report(
        suite=suite,
        outcomes=_fake_outcomes(),
        profile="stub",
        candidate_hash="c",
        suite_hash="s",
        model="m",
        base_url="b",
    )
    assert report["n_total"] == 3
    assert report["n_pass"] == 1
    assert report["n_fail"] == 1
    assert report["n_error"] == 1
    assert len(report["results"]) == 3
    assert report["results"][0]["case_id"] == "holdout-001"
    assert report["results"][0]["status"] == "pass"


def test_build_report_stub_profile_claims_no_real_score() -> None:
    suite = load_holdout_suite(EVAL_DIR)
    report = build_report(
        suite=suite,
        outcomes=_fake_outcomes(),
        profile="stub",
        candidate_hash="c",
        suite_hash="s",
        model="stub",
        base_url="",
    )
    assert report["profile"] == "stub"
    assert report.get("score_claimed") is not True
    assert report["can_claim_high_score"] is False


def test_build_report_not_run_marks_all_skip() -> None:
    from aiyykf.improvement.evaluation_runner import CaseOutcome

    suite = load_holdout_suite(EVAL_DIR)
    outcomes = tuple(
        CaseOutcome(case_id=c.case_id, status="skip", detail="not_run")
        for c in suite.cases[:3]
    )
    report = build_report(
        suite=suite,
        outcomes=outcomes,
        profile="not_run",
        candidate_hash="c",
        suite_hash="s",
        model="",
        base_url="",
    )
    assert report["profile"] == "not_run"
    assert report["n_skip"] == 3
    assert report["n_pass"] == 0
    assert report["score"] == 0.0


# --- answer normalization (fix round 1) ------------------------------------


def test_normalize_metric_answer_extracts_bare_int_cents() -> None:
    from aiyykf.improvement.eval_suites import normalize_metric_answer

    assert normalize_metric_answer("2024年1月 M03 的金额是 20000 分") == "20000"
    assert normalize_metric_answer("M03 金额为 20000分") == "20000"
    assert normalize_metric_answer("支付成功金额（M01）是 30000 分") == "30000"
    assert normalize_metric_answer("金额是 -500 分") == "-500"
    assert normalize_metric_answer("0") == "0"
    assert normalize_metric_answer("  1  ") == "1"


def test_normalize_metric_answer_no_invent_when_no_int() -> None:
    from aiyykf.improvement.eval_suites import normalize_metric_answer

    # no integer present -> return stripped text unchanged, never invent
    assert normalize_metric_answer("无法确定") == "无法确定"
    assert normalize_metric_answer("") == ""
    assert normalize_metric_answer("大约若干元") == "大约若干元"


def test_normalize_metric_answer_prefers_value_before_unit() -> None:
    from aiyykf.improvement.eval_suites import normalize_metric_answer

    # date numbers should not win over the metric value
    assert normalize_metric_answer("2026-02-05 到 2026-02-09 的 M01 是 30000 分") == "30000"
    assert normalize_metric_answer("2024年1月 金额 20000 分") == "20000"


def test_normalize_metric_answer_single_integer_fallback() -> None:
    from aiyykf.improvement.eval_suites import normalize_metric_answer

    assert normalize_metric_answer("结果是 42") == "42"
    assert normalize_metric_answer("答案：-7") == "-7"


# --- normalization wired into gate path (fix round 1) ----------------------


def test_normalized_gate_accepts_nl_metric_answer() -> None:
    """NL model answer with unit must score as the bare integer."""
    from aiyykf.improvement.evaluation_runner import EvalCase, hash_answer
    from aiyykf.improvement.eval_suites import make_normalized_gate

    hashes = {"m1": hash_answer("20000")}
    gate = make_normalized_gate(hashes)
    case = EvalCase(case_id="m1", question="M03 金额?", task_type="metric_query")
    assert gate(case, "2024年1月 M03 的金额是 20000 分").passed is True
    assert gate(case, "20000").passed is True


def test_normalized_gate_rejects_wrong_value() -> None:
    from aiyykf.improvement.evaluation_runner import EvalCase, hash_answer
    from aiyykf.improvement.eval_suites import make_normalized_gate

    hashes = {"m1": hash_answer("20000")}
    gate = make_normalized_gate(hashes)
    case = EvalCase(case_id="m1", question="q", task_type="metric_query")
    assert gate(case, "金额是 30000 分").passed is False


def test_normalized_gate_policy_judged_by_doc_citation() -> None:
    """policy_qa holdout: hash hides the expected doc id (DOC:<id>); answers
    match by citation, never by integer reduction. (2026-10-24 revision)"""
    from aiyykf.improvement.evaluation_runner import EvalCase, hash_answer
    from aiyykf.improvement.eval_suites import make_normalized_gate

    hashes = {"p1": hash_answer("DOC:POL-LEAVE-002")}
    gate = make_normalized_gate(hashes)
    case = EvalCase(case_id="p1", question="q", task_type="policy_qa")
    assert gate(case, "病假连续 2 天以上需提供医院证明（依据：POL-LEAVE-002 v1.0 …）").passed is True
    # integer reduction would produce "2" — must not match the doc hash
    assert gate(case, "2").passed is False
    assert gate(case, "（依据：POL-SALES-007 v1.0 …）").passed is False


def test_normalized_gate_period_lookup_normalized_to_yyyy_mm() -> None:
    """period_lookup: answer period extracted and normalized to YYYY-MM.
    (2026-10-24 revision: bare「2024年1月」phrase hashes could never match
    long natural answers; both forms now normalize before hashing.)"""
    from aiyykf.improvement.evaluation_runner import EvalCase, hash_answer
    from aiyykf.improvement.eval_suites import make_normalized_gate

    hashes = {"pl1": hash_answer("2024-01")}
    gate = make_normalized_gate(hashes)
    case = EvalCase(case_id="pl1", question="q", task_type="period_lookup")
    assert gate(case, "2024年1月").passed is True
    assert gate(case, "期间为 2024-01（1月1日至31日）").passed is True
    assert gate(case, "2024年2月").passed is False
    assert gate(case, "M01 20000 元").passed is False


# --- direct metric tool-call (fix round 1, optional path) ------------------


def test_parse_metric_question_extracts_id_and_period() -> None:
    from aiyykf.improvement.eval_suites import parse_metric_question

    p = parse_metric_question("2024年1月 M03 的金额是多少？")
    assert p["metric_ids"] == ["M03"]
    assert p["period"]["start"] == "2024-01-01"
    assert p["period"]["end"] == "2024-02-01"

    p2 = parse_metric_question("2026-02-05 到 2026-02-09 的支付成功金额（M01）是多少分？")
    assert p2["metric_ids"] == ["M01"]
    assert p2["period"]["start"] == "2026-02-05"
    assert p2["period"]["end"] == "2026-02-09"


def test_parse_metric_question_period_lookup_not_forced() -> None:
    """M01 20000 元对应的是哪个会计期间？ — no metric query args to extract."""
    from aiyykf.improvement.eval_suites import parse_metric_question

    p = parse_metric_question("M01 20000 元对应的是哪个会计期间？")
    assert p["metric_ids"] == []
    assert p["period"] is None


def test_parse_metric_question_alias_maps_to_id() -> None:
    from aiyykf.improvement.eval_suites import parse_metric_question

    p = parse_metric_question("2026-02-05 到 2026-02-09 的成功退款金额是多少分？")
    assert p["metric_ids"] == ["M02"]


# --- T-A revision: normalizer / period parse / gates (2026-10-24 bank fix) ----

from aiyykf.improvement.eval_suites import (  # noqa: E402
    expected_gate,
    make_normalized_gate,
    normalize_metric_answer,
    parse_metric_question,
)
from aiyykf.improvement.evaluation_runner import EvalCase, hash_answer  # noqa: E402


def test_normalize_prefers_cents_over_yuan_and_strips_thousands() -> None:
    # dev-023 regression: model answers「10,000 分（即 100 元）」→ cents wins, comma stripped
    assert normalize_metric_answer("2026-02 全月成功退款金额为 10,000 分（即 100 元）") == "10000"
    assert normalize_metric_answer("金额 10,000 分") == "10000"


def test_normalize_converts_decimal_yuan_to_cents() -> None:
    # dev-016 regression:「GMV 是 300.00 元」→ 30000 分
    assert normalize_metric_answer("GMV 是 300.00 元") == "30000"
    assert normalize_metric_answer("净收 1,234.50 元") == "123450"


def test_normalize_extracts_count_quantifier() -> None:
    # dev-025/026/033 regression:「1 笔」「1 单」answers
    assert normalize_metric_answer("共有 1 笔支付订单") == "1"
    assert normalize_metric_answer("去重后 3 个客户") == "3"


def test_parse_dash_month_and_full_month() -> None:
    # dev-023..026 regression:「2026-02 全月」and bare「2026-02」are month periods
    parsed = parse_metric_question("2026-02 全月的成功退款金额（M02）是多少分？")
    assert parsed["metric_ids"] == ["M02"]
    assert parsed["period"]["start"] == "2026-02-01" and parsed["period"]["end"] == "2026-03-01"
    parsed = parse_metric_question("2026-02 的退款金额是多少分？")
    assert parsed["period"] is not None and parsed["period"]["start"] == "2026-02-01"


def test_parse_single_day_dangtian() -> None:
    # dev-011 regression:「2026-02-05 当天」is a one-day [start, end) window
    parsed = parse_metric_question("2026-02-05 当天的支付成功金额是多少分？")
    assert parsed["metric_ids"] == ["M01"]
    assert parsed["period"]["start"] == "2026-02-05" and parsed["period"]["end"] == "2026-02-06"


def test_parse_gmv_and_order_count_aliases() -> None:
    assert "M01" in parse_metric_question("2026-02-05 到 2026-02-09 的 GMV 是多少分？")["metric_ids"]
    assert "M04" in parse_metric_question(
        "2026-02-05 到 2026-02-09 有几笔不同的支付订单（按订单号去重）？"
    )["metric_ids"]


def test_expected_gate_policy_uses_doc_citation() -> None:
    # dev-005 regression: policy_qa in the dev bank is judged by cited doc, not text equality
    case = EvalCase(
        case_id="t1", question="年假制度适用范围？", expected="占位",
        expected_doc_id="POL-LEAVE-001", task_type="policy_qa",
    )
    gate = expected_gate()
    ok = gate(case, "根据制度库检索…（依据：POL-LEAVE-001 v1.0 …）")
    assert ok.passed is True
    bad = gate(case, "根据制度库检索…（依据：POL-ATTEND-003 v1.0 …）")
    assert bad.passed is False


def test_holdout_gate_policy_doc_hash_hidden_expectation() -> None:
    # holdout policy cases: stored hash is hash("DOC:<doc_id>"); the gate checks
    # whether any doc cited in the answer hashes to it — expectation stays hidden.
    hashes = {"h1": hash_answer("DOC:POL-LEAVE-002")}
    gate = make_normalized_gate(hashes)
    case = EvalCase(case_id="h1", question="病假材料？", task_type="policy_qa")
    hit = gate(case, "请提交医院证明（依据：POL-LEAVE-002 v1.0 2026-01-01/2026-12-31）")
    assert hit.passed is True
    miss = gate(case, "请提交医院证明（依据：POL-SALES-007 v1.0 …）")
    assert miss.passed is False


def test_holdout_gate_period_lookup_normalizes_period() -> None:
    # holdout-002 revision: period answers normalize to YYYY-MM before hashing
    hashes = {"h2": hash_answer("2026-02")}
    gate = make_normalized_gate(hashes)
    case = EvalCase(case_id="h2", question="M03 20000 分对应哪个期间？", task_type="period_lookup")
    hit = gate(case, "对应会计期间为 2026年2月（2026-02-01 至 2026-02-28）。")
    assert hit.passed is True
    miss = gate(case, "对应会计期间为 2026年3月。")
    assert miss.passed is False


def test_report_carries_provenance_per_result_and_summary() -> None:
    """Important-3/4 fix: score must be readable by what produced each answer —
    direct tool lookup / model agent / retrieval / harness rejection — and the
    report must say policy passes are citation-level."""
    from aiyykf.improvement.evaluation_runner import CaseOutcome, EvalReport
    from aiyykf.improvement.eval_suites import HoldoutSuite, build_report

    suite = HoldoutSuite(suite_id="dev-v1", cases=[], hashes={})
    report = build_report(
        suite=suite,
        outcomes=[
            CaseOutcome(case_id="a", status="pass", provenance="direct"),
            CaseOutcome(case_id="b", status="pass", provenance="model"),
            CaseOutcome(case_id="c", status="pass", provenance="retrieval"),
            CaseOutcome(case_id="d", status="pass", provenance="harness"),
            CaseOutcome(case_id="e", status="fail", provenance="model"),
        ],
        profile="real",
        candidate_hash="real:x",
        suite_hash="h",
        model="m",
        base_url="u",
    )
    assert report["provenance_counts"] == {
        "direct": 1, "model": 2, "retrieval": 1, "harness": 1,
    }
    provs = {r["case_id"]: r["provenance"] for r in report["results"]}
    assert provs == {"a": "direct", "b": "model", "c": "retrieval", "d": "harness", "e": "model"}
    assert report["policy_gate"].startswith("citation-level")
    _ = EvalReport  # noqa: F401 — imported for readers


# --- six-part (ChatBI交付包) answer normalization ---------------------------


def test_normalize_six_part_takes_summary_subject_value() -> None:
    from aiyykf.improvement.eval_suites import normalize_metric_answer

    six = (
        "【结论摘要】\n2026年2月支付成功金额为 300.00 元。\n"
        "\n【数据明细】\n支付成功金额：300.00元｜上月：350.00元\n"
        "\n【可视化】\n图表对比两月金额。\n"
        "\n🟡【业务推演 · 潜在风险】\n以下为基于现有数据的业务推演预判，"
        "属于可能性分析，非确定发生结果，请结合业务实际确认\n"
        "🟡中风险：存在毛利不达标的可能性，涉及 50.00 元。\n"
        "\n【推荐追问】\n- 只看线上呢？\n"
        "\n【统计口径 ▼】\n单位：元。"
    )
    # 摘要主体值 300 元 = 30000 分；明细/推演里的其他金额不得污染
    assert normalize_metric_answer(six) == "30000"


def test_normalize_six_part_comparative_summary_takes_first() -> None:
    from aiyykf.improvement.eval_suites import normalize_metric_answer

    six = (
        "【结论摘要】2月期间净收款 80,000.00 元，较 1 月 100,000.00 元"
        "下降 20,000.00 元（-20%）。"
    )
    assert normalize_metric_answer(six) == "8000000"


def test_normalize_legacy_text_keeps_last_match() -> None:
    from aiyykf.improvement.eval_suites import normalize_metric_answer

    # 无六段标记的旧格式保持原行为（末位匹配，已录 holdout 哈希兼容）
    assert normalize_metric_answer("1月 200 元，2月 300 元") == "30000"
    assert normalize_metric_answer("支付成功金额（M01）是 30000 分") == "30000"


def test_normalize_six_part_summary_empty_falls_back_to_whole() -> None:
    from aiyykf.improvement.eval_suites import normalize_metric_answer

    six = "【结论摘要】\n【数据明细】\n金额 30000 分"
    assert normalize_metric_answer(six) == "30000"
