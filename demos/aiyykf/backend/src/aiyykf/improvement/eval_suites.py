"""Eval suite machinery — moved from scripts/run_holdout_eval.py (zero drift).

The admin evaluations API runs these suites in-process; the CLI script is a
thin shell over this module. Hash-gated holdout / inline-expected dev /
doc-citation rag, with honest profile resolution (real/stub/not_run).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from pydantic import BaseModel, ConfigDict

from .evaluation_runner import (
    EXECUTION_KINDS,
    CaseOutcome,
    CasePrompt,
    CaseVerdict,
    EvalCase,
    ExecutionKindError,
    GateResult,
    InvokeResult,
    SkippedCase,
    classify_case,
    enforce_execution_kind,
    hash_gate,
    load_cases,
    load_holdout_hashes,
    run_suite,
    suite_hash,
)

METRIC_TASK_TYPES = {"metric_query", "period_lookup"}
POLICY_TASK_TYPES = {"policy_qa"}
PERIOD_TASK_TYPES = {"period_lookup"}

# integer (optional sign) immediately followed by a unit — the metric value.
_CENTS_RE = re.compile(r"([+-]?\d[\d,，]*)\s*分")
_YUAN_RE = re.compile(r"([+-]?\d[\d,，]*(?:\.\d+)?)\s*元")
_INT_RE = re.compile(r"[+-]?\d+")
_COUNT_RE = re.compile(r"([+-]?\d+)\s*[笔单客个次家条]")
_DOC_ID_RE = re.compile(r"POL-[A-Z]+-\d+")
_PERIOD_ANS_RE = re.compile(
    r"(?:(\d{4})\s*年\s*(\d{1,2})\s*月|(?<!\d)(\d{4})-(\d{2})(?![\d-]))"
)

NORMALIZE_TASK_TYPES = frozenset({"metric_query"})


def _strip_thousands(s: str) -> str:
    return s.replace(",", "").replace("，", "")


_SUMMARY_SECTION_RE = re.compile(r"【结论摘要】([\s\S]*?)(?=【|$)")


def _six_part_summary(text: str) -> str | None:
    """六段式回答取【结论摘要】段；无固定标记（旧格式）返回 None。"""
    m = _SUMMARY_SECTION_RE.search(text or "")
    section = (m.group(1) if m else "").strip()
    return section or None


def normalize_metric_answer(text: str) -> str:
    """Normalize a model metric answer to a bare integer string when possible.

    Priority: N 分 → N；N 元 → ×100 分；N 笔/单/… → N；bare int；single int；
    otherwise unchanged. Never invents a value.

    六段式（ChatBI交付包 V1.1）回答含【结论摘要】等标记与推演/追问区，
    直接对全文取数会抓到明细或推演里的其他金额——评分事实是摘要的
    主体值：先截摘要段并取第一个金额。旧格式（无标记）保持原全文
    末位匹配行为，已录 holdout 哈希不受影响。
    """
    whole = (text or "").strip()
    if not whole:
        return whole
    summary = _six_part_summary(whole)
    if summary is not None:
        cents = _CENTS_RE.findall(summary)
        if cents:
            return _strip_thousands(cents[0])
        yuan = _YUAN_RE.findall(summary)
        if yuan:
            return str(int(round(float(_strip_thousands(yuan[0])) * 100)))
        counts = _COUNT_RE.findall(summary)
        if counts:
            return counts[0]
        # 摘要段无金额线索 → 回落全文旧逻辑
    s = whole
    cents = _CENTS_RE.findall(s)
    if cents:
        return _strip_thousands(cents[-1])
    yuan = _YUAN_RE.findall(s)
    if yuan:
        return str(int(round(float(_strip_thousands(yuan[-1])) * 100)))
    counts = _COUNT_RE.findall(s)
    if counts:
        return counts[-1]
    if re.fullmatch(r"[+-]?\d+", s):
        return s
    stripped = _strip_thousands(s)
    if re.fullmatch(r"[+-]?\d+", stripped):
        return stripped
    ints = _INT_RE.findall(s)
    if len(ints) == 1:
        return ints[0]
    return s


def make_normalized_gate(
    hashes: dict[str, str],
    *,
    normalize_types: frozenset[str] = NORMALIZE_TASK_TYPES,
) -> Callable[[EvalCase, str], Any]:
    """hash_gate wrapper normalizing by task type (metric/policy/period)."""
    base = hash_gate(hashes)

    def _gate(case: EvalCase, actual: str) -> Any:
        text = actual or ""
        want = hashes.get(case.case_id)
        if want is not None and case.task_type in POLICY_TASK_TYPES:
            cited = _DOC_ID_RE.findall(text)
            if any(hash_answer("DOC:" + doc) == want for doc in cited):
                return GateResult(passed=True, detail=None)
            return GateResult(passed=False, detail="holdout hash mismatch")
        if want is not None and case.task_type in PERIOD_TASK_TYPES:
            m = _PERIOD_ANS_RE.search(text)
            if m:
                norm = (
                    f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"
                    if m.group(1)
                    else f"{m.group(3)}-{m.group(4)}"
                )
                if hash_answer(norm) == want:
                    return GateResult(passed=True, detail=None)
            return GateResult(passed=False, detail="holdout hash mismatch")
        if case.task_type in normalize_types:
            text = normalize_metric_answer(text)
        return base(case, text)

    return _gate


from .evaluation_runner import hash_answer  # noqa: E402  (used in gates above)

_ISO_RANGE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*[到至]\s*(\d{4}-\d{2}-\d{2})")
_YEAR_MONTH_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月")
_SINGLE_DAY_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*(?:当天|当日|这一天)")
_DASH_MONTH_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})(?![\d-])")
_METRIC_ID_RE = re.compile(r"M\d{2}")

_METRIC_NAME_TO_ID: tuple[tuple[str, str], ...] = (
    ("支付成功金额", "M01"),
    ("支付订单客单价", "M06"),
    ("支付订单数", "M04"),
    ("支付客户数", "M05"),
    ("成功退款金额", "M02"),
    ("期间净收款", "M03"),
    ("支付总额", "M01"),
    ("退货金额", "M02"),
    ("支付单数", "M04"),
    ("支付人数", "M05"),
    ("支付订单", "M04"),
    ("实际收入", "M03"),
    ("客单价", "M06"),
    ("净收入", "M03"),
    ("订单数", "M04"),
    ("客户数", "M05"),
    ("销售额", "M01"),
    ("GMV", "M01"),
    ("净收", "M03"),
    ("退款", "M02"),
)


def parse_metric_question(question: str) -> dict[str, Any]:
    """Best-effort parse of a simple metric lookup question (forward only)."""
    text = question or ""

    def _month(y: int, mo: int) -> dict[str, str]:
        ny, nm = (y + 1, 1) if mo == 12 else (y, mo + 1)
        return {
            "start": f"{y:04d}-{mo:02d}-01",
            "end": f"{ny:04d}-{nm:02d}-01",
            "tz": "Asia/Shanghai",
        }

    period: dict[str, str] | None = None
    m = _ISO_RANGE_RE.search(text)
    if m:
        period = {"start": m.group(1), "end": m.group(2), "tz": "Asia/Shanghai"}
    else:
        m = _SINGLE_DAY_RE.search(text)
        if m:
            from datetime import date, timedelta

            d = date.fromisoformat(m.group(1))
            nxt = d + timedelta(days=1)
            period = {"start": m.group(1), "end": nxt.isoformat(), "tz": "Asia/Shanghai"}
        else:
            m = _YEAR_MONTH_RE.search(text)
            if m:
                period = _month(int(m.group(1)), int(m.group(2)))
            else:
                m = _DASH_MONTH_RE.search(text)
                if m:
                    period = _month(int(m.group(1)), int(m.group(2)))

    if period is None:
        return {"metric_ids": [], "period": None}

    metric_ids: list[str] = []
    for mid in _METRIC_ID_RE.findall(text):
        if mid not in metric_ids:
            metric_ids.append(mid)
    for name, mid in _METRIC_NAME_TO_ID:
        if name in text and mid not in metric_ids:
            metric_ids.append(mid)

    return {"metric_ids": metric_ids, "period": period}


@dataclass(frozen=True)
class HoldoutRunConfig:
    profile: str | None = None
    limit: int | None = None
    case_ids: tuple[str, ...] | None = None
    dry_run: bool = False
    output_name: str = "holdout-run.json"


@dataclass(frozen=True)
class HoldoutSuite:
    suite_id: str
    cases: list[EvalCase]
    hashes: dict[str, str]


def load_holdout_suite(eval_dir: Path | str) -> HoldoutSuite:
    eval_dir = Path(eval_dir)
    raw = json.loads((eval_dir / "holdout_cases.json").read_text(encoding="utf-8"))
    suite_id = raw.get("suite_id") or "holdout"
    cases = load_cases(eval_dir / "holdout_cases.json")
    hashes = load_holdout_hashes(eval_dir / "holdout_hashes.json")
    return HoldoutSuite(suite_id=suite_id, cases=cases, hashes=hashes)


def load_plain_suite(eval_dir: Path | str, filename: str) -> HoldoutSuite:
    """Dev suites carry inline expectations (no hidden hashes)."""
    eval_dir = Path(eval_dir)
    raw = json.loads((eval_dir / filename).read_text(encoding="utf-8"))
    suite_id = raw.get("suite_id") or filename.removesuffix(".json")
    cases = load_cases(eval_dir / filename)
    return HoldoutSuite(suite_id=suite_id, cases=cases, hashes={})


def expected_gate() -> Callable[[EvalCase, str], GateResult]:
    """Dev gate: inline ``expected`` plaintext, exact match after normalize."""

    def _gate(case: EvalCase, actual: str) -> GateResult:
        text = actual or ""
        if case.task_type in POLICY_TASK_TYPES and case.expected_doc_id:
            ok = case.expected_doc_id in text
            return GateResult(
                passed=ok, detail=None if ok else f"{case.expected_doc_id} not cited"
            )
        if case.expected is None:
            return GateResult(passed=False, detail="no inline expected for case")
        if case.task_type in NORMALIZE_TASK_TYPES:
            text = normalize_metric_answer(text)
        ok = text.strip() == str(case.expected).strip()
        return GateResult(passed=ok, detail=None if ok else "expected mismatch")

    return _gate


def doc_citation_gate() -> Callable[[EvalCase, str], GateResult]:
    """RAG gate: grounded answer must cite ``expected_doc_id``."""

    def _gate(case: EvalCase, actual: str) -> GateResult:
        want = case.expected_doc_id
        if not want:
            return GateResult(passed=False, detail="no expected_doc_id for case")
        ok = want in (actual or "")
        return GateResult(passed=ok, detail=None if ok else f"{want} not cited")

    return _gate


SUITE_FILES: dict[str, tuple[str, str]] = {
    "holdout": ("holdout_cases.json", "hash"),
    "dev": ("dev_cases.json", "expected"),
    "rag": ("rag_dev_cases.json", "doc_id"),
}

# 每套评测真正用的判分口径 —— 报告里必须如实写。
# 之前三套共用一句「citation-level」，但 holdout 比的是哈希归一后的数值、
# dev 比的是内联期望值、rag 才真的只比引用 —— 写错等于把强评测说成弱评测，
# 或者反过来把弱评测说成强评测。两种都是撒谎。
GATE_POLICY: dict[str, str] = {
    "hash": (
        "value-exact (pass = 归一后的数值与哈希门禁的期望值一致)"
    ),
    "expected": (
        "value-exact (pass = 归一后的数值与用例内联期望值一致)"
    ),
    "doc_id": (
        "citation-level (pass = 期望文档被引用；正文内容不评分)"
    ),
}

# E01：user_path（真实 HTTP 入口）套件**单独注册** —— 不混入旧 holdout/dev/rag；
# 旧套件名、门禁口径与既有报告文件名保持不变，不重命名旧结果冒充新证据。
# CLI（run_holdout_eval.py）的 choices 仍只有 holdout/dev/rag，user_path 需另行接线。
USER_PATH_SUITES: dict[str, tuple[str, str]] = {
    "user_path": ("user_path_cases.json", "expected"),
}


def load_suite(
    eval_dir: Path | str, suite_name: str
) -> tuple[HoldoutSuite, Callable[[EvalCase, str], Any]]:
    """Load a suite and build its gate by suite kind."""
    if suite_name not in SUITE_FILES:
        raise ValueError(
            f"unknown suite: {suite_name} (choose from {sorted(SUITE_FILES)})"
        )
    filename, gate_kind = SUITE_FILES[suite_name]
    if gate_kind == "hash":
        suite = load_holdout_suite(eval_dir)
        return suite, make_normalized_gate(suite.hashes)
    suite = load_plain_suite(eval_dir, filename)
    if gate_kind == "expected":
        return suite, expected_gate()
    return suite, doc_citation_gate()


# --- E01：真实 HTTP 入口（user_path）评测 -----------------------------------
#
# 本地 TestClient 只证明与产品**同路由**的进程内 HTTP 契约，不称真实部署端到端
# （真部署端到端要另起后端 + 浏览器）。关键规则：
# - 每个 case 都真的发到产品入口：框架不按 task_type 提前替系统拒答（捷径评分）；
# - execution_kind 与 path_provenance 从**实际请求/响应**读取，不从题集类型推导；
# - 请求/归档不含 expected —— 期望答案只留在测试/判分侧；
# - stub / test-double 的执行冒充 real 一律拒绝（执行身份门禁）。

HTTP_ANALYSIS_ROUTE = "/api/analysis/ask"
HTTP_KNOWLEDGE_ROUTE = "/api/knowledge/ask"


def _http_route_for(prompt: CasePrompt) -> str:
    """工作区路由只决定「去哪个入口提问」。

    它不是拒答依据、不是评分依据、也不是执行身份/来源路径的依据 ——
    那些一律从实际请求/响应读取。
    """
    return HTTP_KNOWLEDGE_ROUTE if prompt.task_type in POLICY_TASK_TYPES else HTTP_ANALYSIS_ROUTE


def _derive_execution_kind(body: dict[str, Any]) -> str:
    """从实际响应读执行身份；响应没带身份就如实记 unknown，不冒充 real。"""
    raw = str(body.get("execution_kind") or "").strip().lower()
    if raw in EXECUTION_KINDS:
        return raw
    if "used_stub_model" in body:
        return "stub" if body.get("used_stub_model") else "real"
    return "unknown"


def _derive_provenance(body: dict[str, Any]) -> str:
    """从实际响应结构读证据来源（检索/模型/直接/HTTP），不看题集标签。"""
    if body.get("provenance"):
        return str(body["provenance"])
    if "refusal_reason" in body or "citations" in body:
        return "retrieval"
    if "tool_summaries" in body or "facts" in body:
        return "model"
    return "http"


def _derive_rejection(status_code: int, body: dict[str, Any]) -> tuple[bool, str | None]:
    """拒答只能从实际响应读 —— 绝不按 task_type 提前判定。"""
    if 400 <= status_code < 500:
        return True, f"http {status_code}"
    if status_code >= 500:
        return False, f"http {status_code} (server error, not a refusal)"
    for key in ("mode", "state"):
        value = str(body.get(key) or "")
        if value in ("needs_clarification", "no_answer"):
            return True, f"{key}={value}"
    if body.get("refusal_reason"):
        return True, f"refusal_reason={body['refusal_reason']}"
    answer = str(
        body.get("answer") or body.get("display_text") or body.get("content") or ""
    ).strip()
    if not answer:
        return True, "empty answer"
    return False, None


def run_http_case(case: "EvalCase | CasePrompt", client: Any, session: Any) -> CaseVerdict:
    """E01 真实入口单例执行：一题一次真实 HTTP 交换，返回观测结论 CaseVerdict。

    session 可以是 CSRF token 字符串，或 {"csrf": ..., "session": ...} 映射。
    **每个 case 都真的发请求** —— 不支持的 task_type 也不能框架代答/代拒。
    """
    prompt = case.as_prompt() if isinstance(case, EvalCase) else case
    route = _http_route_for(prompt)
    # 不调用付费模型：显式 use_real_model=False 强制离线（stub）。
    payload = {"question": prompt.question, "use_real_model": False}

    headers: dict[str, str] = {}
    csrf, cookie = "", None
    if isinstance(session, str):
        csrf = session
    elif session is not None:
        get = getattr(session, "get", None)
        if callable(get):
            csrf = str(get("csrf") or get("csrf_token") or "")
            cookie = get("session")
    if csrf:
        headers["X-CSRF-Token"] = csrf
    if cookie:
        headers["Cookie"] = f"session={cookie}"

    response = client.post(route, json=payload, headers=headers)
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 — 非 JSON 响应也要如实归档
        body = {"raw": str(getattr(response, "text", ""))[:2000]}
    if not isinstance(body, dict):
        body = {"raw": body}
    status_code = int(response.status_code)

    rejected, detail = _derive_rejection(status_code, body)
    answer_text = str(
        body.get("answer") or body.get("display_text") or body.get("content") or ""
    )
    return CaseVerdict(
        case_id=prompt.case_id,
        route=route,
        path="http",  # 来源路径来自真实 HTTP 交换（request 归档可证）
        execution_kind=_derive_execution_kind(body),
        provenance=_derive_provenance(body),
        rejected=rejected,
        status_code=status_code,
        answer_text=answer_text,
        detail=detail,
        request={"method": "POST", "path": route, "body": payload},
        response={"status_code": status_code, "body": body},
    )


def build_http_report(
    *,
    suite_id: str,
    cases: Sequence[EvalCase],
    outcomes: Sequence[CaseOutcome],
    verdicts: Sequence[CaseVerdict],
    candidate_hash: str,
    suite_hash: str,
    gate_kind: str = "expected",
    claimed_execution_kind: str | None = None,
    model: str = "",
) -> dict[str, Any]:
    """E01 报告：写 path / execution_kind / provenance + 逐案归档。

    执行身份以**逐案实际观测**为准；把 stub/test-double 标成 real
    会被 enforce_execution_kind 拒绝（执行身份门禁）。
    """
    observed = [v.execution_kind for v in verdicts]
    execution_kind = enforce_execution_kind(claimed_execution_kind, observed)
    # 只有逐案都是 real 才允许按 real 计成绩；其余一律按 stub 保守处理。
    profile = "real" if execution_kind == "real" else "stub"
    suite = HoldoutSuite(suite_id=suite_id, cases=list(cases), hashes={})
    report = build_report(
        suite=suite,
        outcomes=outcomes,
        profile=profile,
        candidate_hash=candidate_hash,
        suite_hash=suite_hash,
        model=model,
        base_url="",
        gate_kind=gate_kind,
        path="http",
        execution_kind=execution_kind,
    )
    report["execution_kinds"] = {v.case_id: v.execution_kind for v in verdicts}
    report["routes"] = {v.case_id: v.route for v in verdicts}
    report["archives"] = [
        {"case_id": v.case_id, "request": v.request, "response": v.response}
        for v in verdicts
    ]
    return report


def run_http_suite(
    cases: Sequence[EvalCase],
    client: Any,
    session: Any,
    *,
    gate: Callable[[EvalCase, str], Any] | None = None,
    candidate_hash: str = "http-run",
    suite_id: str = "user_path",
    claimed_execution_kind: str | None = None,
) -> dict[str, Any]:
    """E01 user_path runner：一题一次真实 HTTP 交换，复用旧 scorer/gate 判分。

    不按 task_type 提前拒答 —— 每题都由 run_http_case 发到产品入口，
    拒答/通过只按系统实际响应与旧评分语义（classify_case）判定。
    """
    scorer = gate or expected_gate()
    verdicts = [run_http_case(c, client, session) for c in cases]
    outcomes = [
        classify_case(
            c,
            InvokeResult(
                text=v.answer_text,
                rejected=v.rejected,
                detail=v.detail,
                provenance=v.provenance,
            ),
            scorer,
        )
        for c, v in zip(cases, verdicts)
    ]
    return build_http_report(
        suite_id=suite_id,
        cases=cases,
        outcomes=outcomes,
        verdicts=verdicts,
        candidate_hash=candidate_hash,
        suite_hash=suite_hash(list(cases)),
        gate_kind="expected",
        claimed_execution_kind=claimed_execution_kind,
    )



def _open_runtime_store(root: Path) -> Any:
    from ..core.runtime_config import RuntimeConfigStore

    db_path = Path(root) / "var" / "app_state.sqlite"
    if not db_path.exists():
        return None
    try:
        return RuntimeConfigStore(db_path=db_path)
    except Exception:  # noqa: BLE001 — eval must run even without the store
        return None


def resolved_model_kwargs(root: Path) -> dict[str, Any]:
    """ModelGateway kwargs from admin runtime config (DB) over env."""
    from ..core.runtime_config import resolve_model_settings

    store = _open_runtime_store(root)
    try:
        return resolve_model_settings(store).as_gateway_kwargs()
    finally:
        if store is not None:
            store.close()


def resolved_embedding_profile(root: Path) -> str:
    from ..core.runtime_config import resolve_embedding_settings

    store = _open_runtime_store(root)
    try:
        return resolve_embedding_settings(store).effective_profile
    finally:
        if store is not None:
            store.close()


def resolve_profile(cfg: HoldoutRunConfig, *, has_api_key: bool) -> str:
    if cfg.dry_run or cfg.profile == "stub":
        return "stub"
    if cfg.profile == "real":
        return "real" if has_api_key else "not_run"
    return "real" if has_api_key else "not_run"


def _concept_of(case: HoldoutCase) -> str:
    """概念分组（sql-eval 方法学借鉴）：按用例类型/标签归类，评测报告分项出弱点。"""
    tt = case.task_type
    tags = set(case.tags or ())
    if tt in ("unsupported_write", "privacy_reject") or "negative" in tags:
        return "拒绝类"
    if tt == "policy_qa":
        return "制度引用"
    if tt == "period_lookup":
        return "期间查询"
    if tt == "metric_query":
        return "指标查询"
    return "其他"


def _concept_breakdown(
    suite: HoldoutSuite, outcomes: Sequence[CaseOutcome]
) -> dict[str, dict[str, int]]:
    by_case = {c.case_id: c for c in suite.cases}
    out: dict[str, dict[str, int]] = {}
    for o in outcomes:
        c = by_case.get(o.case_id)
        concept = _concept_of(c) if c else "其他"
        slot = out.setdefault(concept, {"total": 0, "pass": 0})
        slot["total"] += 1
        if o.status == "pass":
            slot["pass"] += 1
    return out


def build_report(
    *,
    suite: HoldoutSuite,
    outcomes: Sequence[CaseOutcome],
    profile: str,
    candidate_hash: str,
    suite_hash: str,
    model: str,
    base_url: str,
    gate_kind: str = "doc_id",
    catalog_meta: dict[str, Any] | None = None,
    path: str = "direct",
    execution_kind: str | None = None,
) -> dict[str, Any]:
    n_total = len(outcomes)
    n_pass = sum(1 for o in outcomes if o.status == "pass")
    n_fail = sum(1 for o in outcomes if o.status == "fail")
    n_refused = sum(1 for o in outcomes if o.status == "refused")
    n_skip = sum(1 for o in outcomes if o.status == "skip")
    n_error = sum(1 for o in outcomes if o.status == "error")
    n_run = n_total - n_skip
    score = (n_pass / n_total) if n_total else 0.0

    all_rejected = n_run > 0 and n_refused == n_run
    can_claim = profile == "real" and n_run > 0 and not all_rejected and score >= 0.85

    prov_counts: dict[str, int] = {}
    for o in outcomes:
        if o.provenance:
            prov_counts[o.provenance] = prov_counts.get(o.provenance, 0) + 1

    # E01：来源路径与执行身份必须**同时**记录；执行身份优先用实际观测值
    # （HTTP runner 从响应读），没有观测值时按 profile 如实映射，不冒充。
    if execution_kind is None:
        execution_kind = (
            "real" if profile == "real" else ("stub" if profile == "stub" else "not_run")
        )

    return {
        "suite_id": suite.suite_id,
        "suite_hash": suite_hash,
        "candidate_hash": candidate_hash,
        "profile": profile,
        "path": path,
        "execution_kind": execution_kind,
        "model": model,
        "base_url": base_url,
        "provenance_counts": prov_counts,
        "policy_gate": GATE_POLICY.get(
            gate_kind,
            f"unknown gate kind: {gate_kind}",
        ),
        "n_total": n_total,
        "n_pass": n_pass,
        "n_fail": n_fail,
        "n_refused": n_refused,
        "n_skip": n_skip,
        "n_error": n_error,
        "n_run": n_run,
        "score": round(score, 6),
        "all_rejected": all_rejected,
        "can_claim_high_score": can_claim,
        "score_claimed": can_claim,
        # 2026-10-25：评测证据绑定指标目录版本（目录即代码，P1-4）
        # + 概念分组分项（sql-eval 方法学，P1-5）
        "catalog": catalog_meta or {},
        "by_concept": _concept_breakdown(suite, outcomes),
        "results": [
            {
                "case_id": o.case_id,
                "status": o.status,
                "detail": o.detail,
                "provenance": o.provenance,
            }
            for o in outcomes
        ],
    }


def stub_invoke(prompt: CasePrompt) -> InvokeResult:
    """Deterministic stub: never claims a real answer."""
    raise SkippedCase(f"stub profile — case {prompt.case_id} not really run")


def make_real_invoke(
    *,
    database_path: Path,
    dataset_id: str,
    corpus_dir: Path,
    catalog_path: Path,
    timeout: float = 90.0,
    gateway_kwargs: dict[str, Any] | None = None,
    root: Path | None = None,
) -> Callable[[CasePrompt], str | InvokeResult]:
    """Real AnalysisRunner/ModelGateway tool path OR knowledge answer."""
    from ..agents.model_gateway import ModelGateway
    from ..agents.registry import ToolRegistry
    from ..analysis.catalog import load_catalog
    from ..analysis.graph import run_analysis
    from ..analysis.tools import register_analysis_tools
    from ..core.contracts import RequestContext
    from ..core.identity import Identity
    from ..core.runtime_config import resolve_embedding_settings
    from ..core.policy import policy_budget
    from ..knowledge.answer import answer_policy_question
    from ..knowledge.embeddings import get_embedding_provider

    _emb_store = _open_runtime_store(root) if root else None
    try:
        _emb_settings = resolve_embedding_settings(_emb_store)
    finally:
        if _emb_store is not None:
            _emb_store.close()
    _emb_provider = get_embedding_provider(settings=_emb_settings)
    # 评测与线上一致：默认 temperature=0（确定性）；调用方显式给值（含 None）则透传覆盖。
    _gw_kwargs: dict[str, Any] = {"temperature": 0.0, **(gateway_kwargs or {})}

    def _ctx() -> RequestContext:
        return RequestContext(
            identity=Identity(
                user_id="eval-runner",
                capabilities=frozenset({"run_analysis"}),
                data_scopes=frozenset({"CN-ALL"}),
                doc_scopes=frozenset({"*"}),
            ),
            release_id=None,
            trace_id="eval-runner",
            budget=policy_budget(),
        )

    def _direct_metric_lookup(
        question: str, ctx: Any, registry: Any
    ) -> str | None:
        parsed = parse_metric_question(question)
        if not parsed["metric_ids"] or not parsed["period"]:
            return None
        try:
            obs = registry.invoke(
                "query_metrics",
                {"metric_ids": parsed["metric_ids"], "period": parsed["period"]},
                ctx,
                "eval-direct",
            )
        except Exception:  # noqa: BLE001 — fall back to model path
            return None
        if obs.status != "ok":
            return None
        try:
            data = json.loads(obs.summary or "{}")
        except (json.JSONDecodeError, TypeError):
            return None
        totals = data.get("totals") or {}
        mid = parsed["metric_ids"][0]
        if mid in totals and totals[mid] is not None:
            return str(totals[mid])
        return None

    def _invoke(prompt: CasePrompt) -> str | InvokeResult:
        ctx = _ctx()

        if prompt.task_type in POLICY_TASK_TYPES:
            result = answer_policy_question(
                prompt.question,
                corpus_dir,
                ctx=ctx,
                embedding_provider=_emb_provider,
            )
            answer = (result.get("answer") or "").strip()
            if result.get("mode") == "needs_clarification" and not answer:
                return InvokeResult(text="", rejected=True, detail="needs_clarification", provenance="retrieval")
            if not answer:
                return InvokeResult(text="", rejected=True, detail="empty answer", provenance="retrieval")
            return InvokeResult(text=answer, provenance="retrieval")

        if prompt.task_type in METRIC_TASK_TYPES:
            catalog = load_catalog(catalog_path)
            registry = ToolRegistry()
            register_analysis_tools(
                registry,
                ctx=ctx,
                database_path=database_path,
                dataset_id=dataset_id,
                catalog=catalog,
            )
            direct = _direct_metric_lookup(prompt.question, ctx, registry)
            if direct is not None:
                return InvokeResult(text=direct, provenance="direct")
            gateway = ModelGateway(timeout=timeout, **_gw_kwargs)
            final = run_analysis(gateway, registry, ctx=ctx, question=prompt.question)
            content = (final.get("display_text") or final.get("content") or "").strip()
            if not content:
                return InvokeResult(text="", rejected=True, detail="empty analysis answer", provenance="model")
            return InvokeResult(text=content, provenance="model")

        return InvokeResult(
            text="",
            rejected=True,
            detail=f"unsupported task_type={prompt.task_type}",
            provenance="harness",
        )

    return _invoke


def _filter_cases(
    cases: Sequence[EvalCase], cfg: HoldoutRunConfig
) -> list[EvalCase]:
    selected = list(cases)
    if cfg.case_ids:
        wanted = set(cfg.case_ids)
        selected = [c for c in selected if c.case_id in wanted]
    if cfg.limit is not None and cfg.limit > 0:
        selected = selected[: cfg.limit]
    return selected


def run_eval(
    cfg: HoldoutRunConfig,
    *,
    suite_name: str = "holdout",
    root: Path,
    eval_dir: Path | None = None,
    output_dir: Path | None = None,
    database_path: Path | None = None,
    dataset_id: str = "toy-lifecycle-v1",
    corpus_dir: Path | None = None,
    catalog_path: Path | None = None,
    has_api_key: bool | None = None,
) -> dict[str, Any]:
    """Run a suite end to end and write the report under root/reports/eval."""
    eval_dir = eval_dir or (Path(root) / "eval")
    if not Path(eval_dir).is_dir():
        # fall back to the packaged bank location (tests run with tmp roots)
        from ..core.assets import eval_root

        packaged = eval_root()
        if packaged.is_dir():
            eval_dir = packaged
    output_dir = output_dir or (Path(root) / "reports" / "eval")
    output_dir.mkdir(parents=True, exist_ok=True)

    suite, gate = load_suite(eval_dir, suite_name)
    cases = _filter_cases(suite.cases, cfg)

    gateway_kwargs = resolved_model_kwargs(Path(root))
    if has_api_key is None:
        has_api_key = bool(gateway_kwargs.get("api_key"))

    profile = resolve_profile(cfg, has_api_key=has_api_key)

    from ..agents.model_gateway import ModelGateway

    gateway = ModelGateway(**gateway_kwargs)
    model = gateway.model if profile == "real" else ("stub" if profile == "stub" else "")
    base_url = (gateway.base_url or "") if profile == "real" else ""

    if profile == "stub":
        invoke_fn: Callable[[CasePrompt], str | InvokeResult] = stub_invoke
    elif profile == "real":
        db = database_path or (Path(root) / "var" / "holdout-fixture" / "toy-lifecycle-v1.sqlite")
        corp = corpus_dir or (Path(root) / "assets" / "reviewed-corpus")
        cat = catalog_path or (Path(root) / "assets" / "catalogs" / "metrics-v1.yaml")
        if not db.exists():
            from ..data.fixtures import build_fixture

            manifest = build_fixture("toy-lifecycle-v1", db.parent)
            db = Path(manifest.database_path)
        invoke_fn = make_real_invoke(
            database_path=db,
            dataset_id=dataset_id,
            corpus_dir=corp,
            catalog_path=cat,
            gateway_kwargs=gateway_kwargs,
            root=Path(root),
        )
    else:

        def _skip_invoke(prompt: CasePrompt) -> str | InvokeResult:
            raise SkippedCase("not_run: no API key and not dry_run")

        invoke_fn = _skip_invoke

    shash = suite_hash(cases)
    cand = f"{profile}:{model or 'none'}"

    report_obj = run_suite(
        cases,
        invoke_fn,
        gate,
        candidate_hash=cand,
        suite_id=suite.suite_id,
    )

    catalog_meta: dict[str, Any] = {}
    try:
        from ..core.assets import catalog_path as _packaged_catalog_path

        cat_path = catalog_path or (Path(root) / "assets" / "catalogs" / "metrics-v1.yaml")
        packaged_cat = _packaged_catalog_path()
        cat_file = cat_path if Path(cat_path).is_file() else packaged_cat
        import hashlib as _hl

        cat_bytes = cat_file.read_bytes()
        catalog_meta = {
            "file": str(cat_file.name),
            "sha256": _hl.sha256(cat_bytes).hexdigest()[:16],
        }
    except Exception:  # noqa: BLE001 — 目录元数据缺失不作废评测
        catalog_meta = {}

    report = build_report(
        suite=suite,
        outcomes=report_obj.results,
        profile=profile,
        candidate_hash=cand,
        suite_hash=shash,
        model=model,
        base_url=base_url,
        gate_kind=SUITE_FILES[suite_name][1],
        catalog_meta=catalog_meta,
    )
    report["suite"] = suite_name
    report["embedding_profile"] = resolved_embedding_profile(Path(root))

    out_path = output_dir / cfg.output_name
    out_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    report["_output_path"] = str(out_path)
    return report


def load_env_file(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*([A-Z0-9_]+)=(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2)
            if key not in os.environ:
                os.environ[key] = val


# ---------------------------------------------------------------------------
# 口径质量门禁（T34）
# ---------------------------------------------------------------------------
#
# **为什么要有这一套**：T34 之前，口径变更的「评测」是外部传进来的布尔值，
# 激活服务自己不跑任何检查 —— 于是「激活前评测」靠调用方自觉。
# 现在激活服务自己会跑这套检查，跑不起来 = 不通过。
#
# **它检查什么**（都是结构性事实，不依赖模型）：
# 1. 每个指标的版本链能被严格规则解析（change_log 五字段齐、major 有 migration_note）
# 2. 版本链无重叠、无空洞
# 3. 关键日期能唯一解析出版本（as-of 选版本）
# 4. 每个非首版都带变更原因与审批人（变更原因展示）

CALIBER_CHECK_IDS = (
    "caliber-strict-change-log",
    "caliber-no-overlap",
    "caliber-as-of-resolves",
    "caliber-change-context",
)


class CaliberGateResult(BaseModel):
    """The verdict of the caliber quality gate.

    ``passed`` is False when the gate could not run —
    **「门禁跑不起来」不等于「门禁通过」**。
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    passed: bool
    checks: tuple[dict[str, Any], ...] = ()
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "checks": list(self.checks),
            "detail": self.detail,
        }


def run_caliber_gate(catalog_path: Path | str) -> CaliberGateResult:
    """Run the caliber quality gate against a catalog.

    **Pure structure** — no model, no database. It answers one question:
    "is this catalog safe to serve numbers from?"
    """
    from datetime import date

    from ..analysis.caliber import CaliberError, resolve_version
    from ..analysis.caliber_governance import catalog_hash
    from ..analysis.catalog import load_catalog

    checks: list[dict[str, Any]] = []
    path = Path(catalog_path)

    if not path.exists():
        return CaliberGateResult(
            passed=False,
            checks=(),
            detail=f"指标目录不存在: {path}",
        )

    try:
        catalog = load_catalog(path)
    except Exception as exc:  # noqa: BLE001 — 跑不起来就是不过
        # **加载失败也要指出是哪一项不达标**，而不是只丢一句异常。
        # 目录加载器本身就会拒重叠区间和不合规的 change_log，
        # 所以异常消息里往往已经写清了原因 —— 把它映射到对应的检查项，
        # 调用方才知道该改哪儿。
        message = str(exc)
        if "区间重叠" in message:
            failed_id = "caliber-no-overlap"
        elif "change_log" in message or "版本定义无效" in message:
            failed_id = "caliber-strict-change-log"
        else:
            failed_id = "caliber-load"
        return CaliberGateResult(
            passed=False,
            checks=(
                {"id": failed_id, "passed": False, "detail": message[:500]},
            ),
            detail=f"指标目录加载失败: {type(exc).__name__}: {message}",
        )

    # 1) 严格 change_log 规则
    strict_errors: list[str] = []
    version_count = 0
    for metric_id in catalog.metric_ids:
        metric = catalog.get(metric_id)
        for index, version in enumerate(metric.versions):
            version_count += 1
            for change in version.change_log:
                missing = [
                    f
                    for f in ("type", "reason", "author", "approved_by", "date")
                    if not str(getattr(change, f, "") or "").strip()
                ]
                if missing:
                    strict_errors.append(
                        f"{metric_id}/{version.semver} 缺 change_log 字段: {', '.join(missing)}"
                    )
                if (
                    index > 0
                    and str(change.type or "").lower() in ("major", "breaking")
                    and not str(change.migration_note or "").strip()
                ):
                    strict_errors.append(
                        f"{metric_id}/{version.semver} 破坏性变更缺 migration_note"
                    )
    checks.append(
        {
            "id": "caliber-strict-change-log",
            "passed": not strict_errors,
            "detail": "; ".join(strict_errors[:5]) if strict_errors else
            f"{version_count} 个版本全部合规",
        }
    )

    # 2) 无重叠
    overlap_errors: list[str] = []
    for metric_id in catalog.metric_ids:
        versions = sorted(catalog.get(metric_id).versions, key=lambda v: v.valid_from)
        for earlier, later in zip(versions, versions[1:]):
            if earlier.valid_to is None or earlier.valid_to >= later.valid_from:
                overlap_errors.append(
                    f"{metric_id} {earlier.semver}~{later.semver} 区间重叠"
                )
    checks.append(
        {
            "id": "caliber-no-overlap",
            "passed": not overlap_errors,
            "detail": "; ".join(overlap_errors[:5]) if overlap_errors else
            f"{len(catalog.metric_ids)} 个指标版本链无重叠",
        }
    )

    # 3) as-of 选版本：每个版本链的每个中点都能唯一解析
    resolve_errors: list[str] = []
    for metric_id in catalog.metric_ids:
        versions = catalog.get(metric_id).versions
        for version in versions:
            probe = version.valid_from
            try:
                resolve_version(versions, probe, metric_id)
            except CaliberError as exc:
                resolve_errors.append(f"{metric_id}@{probe.isoformat()}: {exc}")
    checks.append(
        {
            "id": "caliber-as-of-resolves",
            "passed": not resolve_errors,
            "detail": "; ".join(resolve_errors[:5]) if resolve_errors else
            "所有生效日均可唯一解析版本",
        }
    )

    # 4) 变更原因与审批人可展示
    context_missing: list[str] = []
    for metric_id in catalog.metric_ids:
        for version in catalog.get(metric_id).versions:
            if not version.change_log:
                continue
            change = version.change_log[-1]
            if not str(change.reason or "").strip() or not str(
                change.approved_by or ""
            ).strip():
                context_missing.append(f"{metric_id}/{version.semver}")
    checks.append(
        {
            "id": "caliber-change-context",
            "passed": not context_missing,
            "detail": "; ".join(context_missing[:5]) if context_missing else
            "所有版本变更均带原因与审批人",
        }
    )

    passed = all(bool(c["passed"]) for c in checks)
    return CaliberGateResult(
        passed=passed,
        checks=tuple(checks),
        detail=f"catalog_hash={catalog_hash(path)[:12]}",
    )
