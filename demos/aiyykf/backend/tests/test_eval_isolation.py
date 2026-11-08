"""A9: the eval isolation contract, tested on its own.

Plan 05 (T17) promised 'tests/test_eval_isolation.py' and named it in the
acceptance command. The file never existed.

Isolation is the whole point of a holdout set. If the agent can see the
expected answer, the score measures nothing. So this file is entirely
about one question:

    **can the agent reach the expected answer?**

Three ways it could, and each gets its own test:
    1. by being handed it in the prompt;
    2. by reading it off the disk;
    3. by getting it leaked into the report.
"""

from __future__ import annotations

import json
from pathlib import Path

from aiyykf.improvement.evaluation_runner import (
    CasePrompt,
    EvalCase,
    EvalGoldChunk,
    InvokeResult,
    exact_match_gate,
    hash_answer,
    hash_gate,
    load_cases,
    load_holdout_hashes,
    run_suite,
    suite_hash,
)

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


def _case(cid: str = "h-1", expected: str | None = "30000") -> EvalCase:
    return EvalCase(case_id=cid, question="2月支付金额是多少？", expected=expected)


# ---------------------------------------------------------------------------
# 1. the prompt must not carry the answer
# ---------------------------------------------------------------------------


def test_the_agent_visible_prompt_has_no_expected_field() -> None:
    """被评测的 Agent 看到的东西里不允许有 expected。"""
    prompt = _case().as_prompt()
    dumped = prompt.model_dump()
    assert "expected" not in dumped
    assert "expected_doc_id" not in dumped
    assert "gold_chunks" not in dumped


def test_the_expected_answer_does_not_leak_into_the_prompt() -> None:
    """答案的值本身也不能出现在 prompt 里 —— 字段名检查不够。"""
    secret = "SECRET-ANSWER-42"
    case = EvalCase(case_id="x", question="q", expected=secret)
    dumped = json.dumps(case.as_prompt().model_dump(), ensure_ascii=False)
    assert secret not in dumped


def test_the_invoke_function_never_receives_the_answer() -> None:
    """实际调用 Agent 的那个函数，签名里就不该有答案。"""
    seen: list[CasePrompt] = []

    def invoke(prompt: CasePrompt):
        seen.append(prompt)
        return "30000"

    run_suite([_case()], invoke, exact_match_gate, candidate_hash="h", suite_id="holdout")
    assert len(seen) == 1
    assert "30000" not in json.dumps(seen[0].model_dump(), ensure_ascii=False)


def test_a_case_prompt_cannot_even_be_constructed_with_an_answer() -> None:
    """连构造都构造不出来 —— 不靠调用方自觉。"""
    try:
        CasePrompt(case_id="x", question="q", expected="30000")  # type: ignore[call-arg]
    except Exception as exc:
        assert "expected" in str(exc).lower()
    else:
        raise AssertionError("CasePrompt 不应该接受 expected")


# ---------------------------------------------------------------------------
# 2. the answer must not be readable off disk by the agent
# ---------------------------------------------------------------------------


def test_the_holdout_cases_file_carries_no_plaintext_answers() -> None:
    """保留集的答案不能是明文 —— 只能是哈希。"""
    raw = json.loads((EVAL_DIR / "holdout_cases.json").read_text(encoding="utf-8"))
    cases = raw["cases"]
    assert cases
    for c in cases:
        assert not c.get("expected"), c.get("case_id")


def test_the_holdout_hashes_file_is_all_sha256() -> None:
    hashes = load_holdout_hashes(EVAL_DIR / "holdout_hashes.json")
    assert hashes
    for case_id, digest in hashes.items():
        assert len(digest) == 64, case_id
        assert all(ch in "0123456789abcdef" for ch in digest), case_id


def test_the_hash_gate_matches_the_hidden_answer() -> None:
    """哈希门能判对错 —— 说明它比的是答案，不是「有没有作答」。"""
    hashes = {"h-1": hash_answer("30000")}
    gate = hash_gate(hashes)
    assert gate(EvalCase(case_id="h-1", question="q", expected=None), "30000").passed
    assert not gate(EvalCase(case_id="h-1", question="q", expected=None), "40000").passed


def test_the_hash_gate_fails_closed_on_an_unknown_case() -> None:
    """题库里没有的 case -> 判失败。宁可错杀，不可放过。"""
    gate = hash_gate({"h-1": hash_answer("30000")})
    assert not gate(EvalCase(case_id="h-unknown", question="q", expected=None), "30000").passed


def test_the_dev_and_holdout_suites_have_different_secrets() -> None:
    """开发集有明文答案、保留集没有 —— 两套题的保密等级不同。"""
    dev = load_cases(EVAL_DIR / "dev_cases.json")
    holdout = load_cases(EVAL_DIR / "holdout_cases.json")
    assert any(c.expected for c in dev)
    assert all(c.expected is None for c in holdout)


# ---------------------------------------------------------------------------
# 3. the answer must not leak into the report
# ---------------------------------------------------------------------------


def test_the_report_does_not_carry_the_expected_answer() -> None:
    """报告里不能出现答案明文 —— 报告会被人看到、会被引用。"""
    secret = "SECRET-ANSWER-42"
    cases = [EvalCase(case_id="h-1", question="q", expected=secret)]

    def invoke(prompt: CasePrompt):
        return secret

    report = run_suite(cases, invoke, exact_match_gate, candidate_hash="h", suite_id="holdout")
    dumped = json.dumps(report.model_dump(), ensure_ascii=False, default=str)
    assert secret not in dumped


def test_the_suite_hash_does_not_leak_the_answer() -> None:
    """suite_hash 是哈希，不是答案的容器。"""
    secret = "SECRET-ANSWER-42"
    cases = [EvalCase(case_id="h-1", question="q", expected=secret)]
    digest = suite_hash(cases)
    assert len(digest) == 64
    assert secret not in digest


def test_the_suite_hash_changes_when_the_answer_changes() -> None:
    """改了答案，题集哈希必须变 —— 否则冻结哈希就冻结不住任何东西。"""
    a = suite_hash([EvalCase(case_id="h-1", question="q", expected="30000")])
    b = suite_hash([EvalCase(case_id="h-1", question="q", expected="40000")])
    assert a != b


def test_the_suite_hash_ignores_the_gold_chunks() -> None:
    """块级标注不进端到端题集哈希 —— 判分口径互不干扰。"""
    base = EvalCase(case_id="h-1", question="q", expected="30000")
    annotated = EvalCase(
        case_id="h-1",
        question="q",
        expected="30000",
        gold_chunks=(EvalGoldChunk(doc_id="d1", must_include=("x",)),),
    )
    assert suite_hash([base]) == suite_hash([annotated])


def test_a_rejection_is_recorded_as_a_refusal_not_a_pass() -> None:
    """拒绝作答不能算「答对了」—— 除非题目本来就是要它拒绝。"""
    cases = [EvalCase(case_id="h-1", question="q", expected="30000")]

    def invoke(prompt: CasePrompt):
        return InvokeResult(text="我不知道", rejected=True)

    report = run_suite(cases, invoke, exact_match_gate, candidate_hash="h", suite_id="holdout")
    assert report.n_refused == 1
    assert report.n_pass == 0
    assert report.all_rejected is True
    assert report.can_claim_high_score is False
