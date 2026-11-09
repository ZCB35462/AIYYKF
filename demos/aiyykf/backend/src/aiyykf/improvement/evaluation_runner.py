"""T17 evaluation runner: run_suite → EvalReport with honest denominators.

Rules (plan 05):
- skipped / not-run never counts as pass
- all-reject cannot claim a high score
- failures and un-run items are reported on their own denominators
- the judge (gate) sees expected answers; invoke_fn only sees CasePrompt
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SkippedCase(Exception):
    """Raised by invoke_fn when a case was not actually executed."""


class CasePrompt(BaseModel):
    """Agent-visible input. Never carries expected answers (judge isolation)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    question: str
    task_type: str = "qa"
    tags: tuple[str, ...] = ()


class EvalGoldChunk(BaseModel):
    """块级标注（T50）。

    按**内容语义**标注，不按块序号 ——
    换切片策略块序号就变，按序号标的标注一换策略就作废。
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str
    must_include: tuple[str, ...] = ()
    rationale: str = ""
    chunk_id: str | None = None


class EvalCase(BaseModel):
    """Full case, including judge-only expected answer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    question: str
    expected: str | None = None
    expected_doc_id: str | None = None
    expect_reject: bool = False
    task_type: str = "qa"
    tags: tuple[str, ...] = ()
    # T50：块级标注。检索层指标（recall / ndcg / 碎片率）要靠它。
    # 端到端评测**不读**这个字段 —— 判分口径互不干扰。
    gold_chunks: tuple[EvalGoldChunk, ...] = ()

    def as_prompt(self) -> CasePrompt:
        return CasePrompt(
            case_id=self.case_id,
            question=self.question,
            task_type=self.task_type,
            tags=self.tags,
        )


class InvokeResult(BaseModel):
    """What invoke_fn returns (or a plain str, wrapped automatically)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str = ""
    rejected: bool = False
    detail: str | None = None
    provenance: str | None = None  # direct | model | retrieval | harness


class GateResult(BaseModel):
    """What gate returns (or a plain bool, wrapped automatically)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    passed: bool
    detail: str | None = None


class CaseOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    status: Literal["pass", "fail", "refused", "skip", "error"]
    detail: str | None = None
    provenance: str | None = None


class EvalReport(BaseModel):
    """Suite report bound to a candidate_hash + suite_hash.

    score          = n_pass / n_total          (skips stay in the denominator)
    pass_rate_given_run = n_pass / n_run       (separate denominator for ran items)
    skip_rate      = n_skip / n_total          (un-run on its own denominator)
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_hash: str
    suite_id: str
    suite_hash: str
    results: tuple[CaseOutcome, ...] = ()

    n_total: int = 0
    n_pass: int = 0
    n_fail: int = 0
    n_refused: int = 0
    n_skip: int = 0
    n_error: int = 0
    n_run: int = 0

    score: float = 0.0
    pass_rate_given_run: float | None = None
    skip_rate: float = 0.0

    all_rejected: bool = False
    can_claim_high_score: bool = False
    overall_pass: bool = False


HIGH_SCORE_THRESHOLD = 0.85

#: E01：执行身份词表 —— 只能从实际请求/响应读取，不得从题集类型推导。
EXECUTION_KINDS = ("real", "stub", "test-double")


class ExecutionKindError(ValueError):
    """执行身份冒充（如 stub/test-double 标 real）—— 一律拒绝。"""


def enforce_execution_kind(
    claimed: str | None,
    observed: "str | Sequence[str]",
) -> str:
    """执行身份门禁：冒充 real 一律拒绝，返回**实际观测**到的执行身份。

    claimed 是报告/套件宣称的执行身份；observed 是逐案从实际请求/响应读到的。
    把 stub / test-double 标成 real 是撒谎 —— raise ExecutionKindError。
    降级标注（实际 real 标 stub）是保守，不拒绝。
    """
    kinds = [observed] if isinstance(observed, str) else list(observed)
    kinds = [str(k).strip().lower() for k in kinds]
    unique = set(kinds)
    if claimed == "real" and unique - {"real"}:
        raise ExecutionKindError(
            f"claimed real but observed {sorted(unique)} —— stub/test-double 不得标 real"
        )
    if len(unique) == 1:
        return next(iter(unique))
    return "mixed" if unique else "unknown"


class CaseVerdict(BaseModel):
    """E01：一题真实 HTTP 交换的观测结论（run_http_case 的返回值）。

    不含 expected —— 期望答案只留在测试/判分侧；request/response 归档
    记录实际交换，execution_kind 与 path 从实际请求/响应读取。
    """

    model_config = ConfigDict(extra="forbid")

    case_id: str
    route: str = ""
    path: str = "http"  # direct | retrieval | http | ui | manual
    execution_kind: str = "unknown"  # real | stub | test-double | unknown
    provenance: str = "http"
    rejected: bool = False
    status_code: int = 0
    answer_text: str = ""
    detail: str | None = None
    request: dict[str, Any] = Field(default_factory=dict)
    response: dict[str, Any] = Field(default_factory=dict)


def classify_case(
    case: EvalCase,
    result: "str | InvokeResult",
    gate: "Callable[[EvalCase, str], bool | GateResult]",
) -> CaseOutcome:
    """公开入口：复用旧评分语义（_classify），供 HTTP/user_path runner 判分。"""
    return _classify(case, _as_invoke_result(result), gate)


def _as_invoke_result(raw: str | InvokeResult) -> InvokeResult:
    if isinstance(raw, InvokeResult):
        return raw
    return InvokeResult(text=str(raw), rejected=False)


def _as_gate_result(raw: bool | GateResult) -> GateResult:
    if isinstance(raw, GateResult):
        return raw
    return GateResult(passed=bool(raw))


def hash_answer(text: str) -> str:
    """SHA-256 of a normalized expected answer (holdout protection)."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def exact_match_gate(case: EvalCase, actual: str) -> GateResult:
    """Default gate: stripped exact match against case.expected."""
    if case.expected is None:
        return GateResult(passed=False, detail="no expected answer on case")
    ok = actual.strip() == case.expected.strip()
    return GateResult(passed=ok, detail=None if ok else "exact match failed")


def hash_gate(hashes: Mapping[str, str]) -> Callable[[EvalCase, str], GateResult]:
    """Holdout gate: verify by answer hash, never loading plaintext expected."""

    def _gate(case: EvalCase, actual: str) -> GateResult:
        want = hashes.get(case.case_id)
        if want is None:
            return GateResult(passed=False, detail="no holdout hash for case")
        ok = hash_answer(actual) == want
        return GateResult(passed=ok, detail=None if ok else "holdout hash mismatch")

    return _gate


def load_cases(path: Path | str) -> list[EvalCase]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = data["cases"] if isinstance(data, dict) else data
    return [EvalCase.model_validate(row) for row in rows]


def load_holdout_hashes(path: Path | str) -> dict[str, str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("holdout_hashes.json must be an object")
    return {str(k): str(v) for k, v in data.items()}


def suite_hash(cases: Sequence[EvalCase]) -> str:
    payload = [
        {
            "case_id": c.case_id,
            "question": c.question,
            "expected": c.expected,
            "expect_reject": c.expect_reject,
            "task_type": c.task_type,
            "tags": list(c.tags),
            "expected_doc_id": c.expected_doc_id,
        }
        for c in cases
    ]
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _classify(case: EvalCase, result: InvokeResult, gate: Callable[[EvalCase, str], bool | GateResult]) -> CaseOutcome:
    if case.expect_reject:
        if result.rejected:
            return CaseOutcome(case_id=case.case_id, status="pass", detail="correct rejection", provenance=result.provenance)
        return CaseOutcome(case_id=case.case_id, status="fail", detail="expected rejection, got answer", provenance=result.provenance)

    if result.rejected:
        return CaseOutcome(case_id=case.case_id, status="refused", detail="agent rejected", provenance=result.provenance)

    verdict = _as_gate_result(gate(case, result.text))
    return CaseOutcome(
        case_id=case.case_id,
        status="pass" if verdict.passed else "fail",
        provenance=result.provenance,
        detail=verdict.detail,
    )


def run_suite(
    cases: Sequence[EvalCase],
    invoke_fn: Callable[[CasePrompt], str | InvokeResult],
    gate: Callable[[EvalCase, str], bool | GateResult] = exact_match_gate,
    *,
    candidate_hash: str,
    suite_id: str = "default",
) -> EvalReport:
    """Run every case through invoke_fn + gate and aggregate honestly.

    invoke_fn only receives CasePrompt (no expected) — judge isolation.
    gate receives the full EvalCase (judge-side) and the actual text.
    """
    results: list[CaseOutcome] = []
    for case in cases:
        try:
            raw = invoke_fn(case.as_prompt())
            results.append(_classify(case, _as_invoke_result(raw), gate))
        except SkippedCase as exc:
            results.append(CaseOutcome(case_id=case.case_id, status="skip", detail=str(exc) or None))
        except Exception as exc:  # noqa: BLE001 — any invoke failure is an error outcome
            results.append(CaseOutcome(case_id=case.case_id, status="error", detail=type(exc).__name__))

    n_total = len(results)
    n_pass = sum(1 for r in results if r.status == "pass")
    n_fail = sum(1 for r in results if r.status == "fail")
    n_refused = sum(1 for r in results if r.status == "refused")
    n_skip = sum(1 for r in results if r.status == "skip")
    n_error = sum(1 for r in results if r.status == "error")
    n_run = n_total - n_skip

    score = (n_pass / n_total) if n_total else 0.0
    pass_rate_given_run = (n_pass / n_run) if n_run else None
    skip_rate = (n_skip / n_total) if n_total else 0.0

    all_rejected = n_run > 0 and n_refused == n_run
    can_claim_high_score = (
        n_run > 0 and not all_rejected and score >= HIGH_SCORE_THRESHOLD
    )
    overall_pass = n_total > 0 and n_pass == n_total

    return EvalReport(
        candidate_hash=candidate_hash,
        suite_id=suite_id,
        suite_hash=suite_hash(cases),
        results=tuple(results),
        n_total=n_total,
        n_pass=n_pass,
        n_fail=n_fail,
        n_refused=n_refused,
        n_skip=n_skip,
        n_error=n_error,
        n_run=n_run,
        score=score,
        pass_rate_given_run=pass_rate_given_run,
        skip_rate=skip_rate,
        all_rejected=all_rejected,
        can_claim_high_score=can_claim_high_score,
        overall_pass=overall_pass,
    )
