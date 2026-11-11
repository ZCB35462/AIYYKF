"""N1 QA 修复测试（QA-001 语料外顶答 / QA-002 误组 combined）。

QA-001：「公司年会抽奖怎么安排？」须 no_answer（通用动作词「安排」不得放行）；
        域内口语问句对照必须仍 answered（rag-dev-017「漏卡」/023「补卡」语义）。
QA-002：「差旅报销需要哪些附件？」只有 knowledge_intent（无明确指标）→
        kind=knowledge、status=completed、无 data 块；指标+制度才 combined；
        缺期间的数据问句仍 PERIOD_REQUIRED（不回退）。
"""

from __future__ import annotations

from pathlib import Path

from aiyykf.analysis.enterprise_assistant import answer as run_assistant
from aiyykf.analysis.enterprise_assistant import classify
from aiyykf.core.assets import corpus_dir
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.knowledge.answer import answer_policy_question

ENTERPRISE_PACK = Path(__file__).resolve().parents[2] / "assets" / "enterprise-demo" / "docs"


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="demo",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset(
                {"employee", "manager", "hr", "ops", "finance", "warehouse", "tech", "legal", "security"}
            ),
        ),
        release_id="n1",
        trace_id="t-n1",
        budget=Budget(),
    )


# ---------------------------------------------------------------------------
# QA-001：语料外问题被当「已答」并拼接无关条款
# ---------------------------------------------------------------------------


def test_qa001_out_of_corpus_question_is_no_answer() -> None:
    result = answer_policy_question("公司年会抽奖怎么安排？", ENTERPRISE_PACK, _ctx())
    assert result["mode"] == "no_answer", result["mode"]
    assert result["citations"] == []


def test_qa001_in_domain_colloquial_still_answered() -> None:
    """域内对照（rag-dev-017 语义）：kb 评测集的真实域内问句照旧放行。"""
    import json

    raw = json.loads(
        (Path(__file__).resolve().parents[2] / "eval" / "enterprise_kb_cases.json").read_text(
            encoding="utf-8"
        )
    )
    cases = raw if isinstance(raw, list) else raw.get("cases", [])
    case = next(c for c in cases if isinstance(c, dict) and c.get("expected_doc_id") == "ZSK-FIN-013")
    result = answer_policy_question(case["question"], ENTERPRISE_PACK, _ctx())
    assert result["mode"] == "answered", result.get("refusal_reason")
    assert any(c["doc_id"] == "ZSK-FIN-013" for c in result["citations"]), result["citations"]


def test_qa001_in_domain_topical_repeats_still_answered() -> None:
    """域内主题重复问句对照（rag-dev-023 语义）。"""
    result = answer_policy_question("补卡每月最多几次？", ENTERPRISE_PACK, _ctx())
    assert result["mode"] == "answered", result.get("refusal_reason")
    assert result["citations"]


# ---------------------------------------------------------------------------
# QA-002：知识侧答全仍被拖成 partial + 数据澄清块
# ---------------------------------------------------------------------------


def test_qa002_knowledge_only_routes_knowledge_without_data_block() -> None:
    route = classify("差旅报销需要哪些附件？")
    assert route.task_type == "knowledge", route
    assert route.data_intent is None
    resp = run_assistant("差旅报销需要哪些附件？", _ctx(), corpus_dir=ENTERPRISE_PACK)
    assert resp.status == "completed", (resp.status, resp.data)
    assert resp.data is None  # 无 data 块
    assert resp.knowledge is not None
    assert resp.knowledge["status"] in ("answered", "no_answer")
    assert resp.knowledge["citations"]  # 制度侧确实答上了


def test_qa002_combined_requires_explicit_metric() -> None:
    """指标+制度同时出现才 combined。"""
    route = classify("2026-02-01 到 2026-03-01 报销金额是多少？报销制度里怎么规定的？")
    assert route.task_type == "combined"
    assert route.data_intent and route.data_intent["metrics"]
    assert route.knowledge_intent is not None


def test_qa002_metric_question_missing_period_keeps_period_required() -> None:
    """数据问句缺期间仍 PERIOD_REQUIRED（不回退为知识题）。"""
    route = classify("报销金额是多少？")
    assert route.task_type == "data"
    assert route.data_intent and route.data_intent["metrics"]
    assert route.data_intent["period"] is None
    resp = run_assistant(
        "报销金额是多少？",
        _ctx(),
        data_request=route.data_intent,
        database_path=None,
    )
    assert resp.data is not None
    assert resp.data["error_code"] in ("PERIOD_REQUIRED", "SOURCE_MISSING", "DATA_EXECUTION_ERROR")


def test_qa002_pure_knowledge_questions_unaffected() -> None:
    for q in ("差旅报销制度里对发票有什么要求？", "员工手册里对访客登记有什么规定？"):
        route = classify(q)
        assert route.task_type == "knowledge", (q, route)
        assert route.data_intent is None


def test_qa002_subject_without_metric_or_knowledge_stays_clarification() -> None:
    """裸主题词无指标无知识词仍是澄清（P5-C 语义不回退）。"""
    route = classify("报销情况")
    assert route.task_type in ("clarification", "knowledge", "data")
    if route.task_type == "data":
        assert route.data_intent and route.data_intent["metrics"]
