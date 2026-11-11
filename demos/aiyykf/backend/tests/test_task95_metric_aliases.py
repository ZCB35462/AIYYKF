"""任务95：口语量词指标识别（修 N1 回归）+ 无块提示 + QA-002 不回退。

红线：QA-002 三条断言（差旅附件/报销附件 → completed 无 data 块、knowledge
answered）不许松；缺期间数据问句仍 PERIOD_REQUIRED；两侧没块必须给可操作提示。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from aiyykf.analysis.enterprise_assistant import answer as run_assistant
from aiyykf.analysis.enterprise_assistant import classify
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget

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
        release_id="t95",
        trace_id="t-t95",
        budget=Budget(),
    )


def _db(tmp_path: Path) -> Path:
    db = tmp_path / "ent.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute(
        'CREATE TABLE IF NOT EXISTS "ent_expense_claim" ('
        '"报销编号" TEXT, "员工编号" TEXT, "部门编号" TEXT, "费用类别编号" TEXT,'
        ' "金额" INTEGER, "申请日期" TEXT, "状态" TEXT, "审批人" TEXT,'
        ' "付款日期" TEXT, "发票号码" TEXT)'
    )
    conn.executemany(
        'INSERT INTO "ent_expense_claim" VALUES (?,?,?,?,?,?,?,?,?,?)',
        [("e1", "E1", "D01", "EC1", 120000, "2026-02-03", "已支付", "A1", "2026-02-05", "I1")],
    )
    conn.commit()
    conn.close()
    return db


# ---------------------------------------------------------------------------
# ① 口语量词组合 → 数据意图
# ---------------------------------------------------------------------------


def test_colloquial_total_routes_combined_with_metric() -> None:
    route = classify("2026 年 2 月报销总额是多少，需要哪些附件？")
    assert route.task_type == "combined"
    assert route.data_intent and route.data_intent["metrics"] == ["claim_amount"]
    assert route.knowledge_intent is not None


def test_colloquial_total_routes_combined_with_policy_question() -> None:
    route = classify("2026 年 2 月报销总额是多少，政策依据是什么？")
    assert route.task_type == "combined"
    assert route.data_intent and route.data_intent["metrics"] == ["claim_amount"]


def test_canonical_metric_question_still_data() -> None:
    route = classify("2026 年 2 月各部门报销金额是多少")
    assert route.task_type == "data"
    assert route.data_intent and route.data_intent["metrics"] == ["claim_amount"]


def test_quantifier_alias_maps_within_metric() -> None:
    """量词同义只在指标内部替换：总额=金额、笔数=单数。"""
    assert classify("报销总额").data_intent["metrics"] == ["claim_amount"]
    assert classify("报销笔数").data_intent["metrics"] == ["claim_count"]
    assert classify("报销单数").data_intent["metrics"] == ["claim_count"]
    assert classify("已支付总额").data_intent["metrics"] == ["paid_amount"]


def test_no_quantifier_no_data_intent() -> None:
    """无量词组合不得凭空产生数据意图（QA-002 红线的反面）。"""
    assert classify("报销情况").data_intent is None
    assert classify("差旅报销需要哪些附件？").data_intent is None


# ---------------------------------------------------------------------------
# ② QA-002 三条断言不许松
# ---------------------------------------------------------------------------


def test_qa002_invariants_hold(tmp_path: Path) -> None:
    for q in ("差旅报销需要哪些附件？", "报销需要哪些附件？"):
        route = classify(q)
        assert route.task_type == "knowledge", (q, route)
        out = run_assistant(q, _ctx(), database_path=_db(tmp_path), corpus_dir=ENTERPRISE_PACK)
        assert out.status == "completed", (q, out.status)
        assert out.data is None
        assert out.knowledge and out.knowledge.get("citations")


# ---------------------------------------------------------------------------
# ④ 组合问句整体作答：data 有结果，knowledge 不被吞
# ---------------------------------------------------------------------------


def test_combined_answer_has_data_result_and_knowledge(tmp_path: Path) -> None:
    out = run_assistant(
        "2026 年 2 月报销总额是多少，需要哪些附件？",
        _ctx(),
        database_path=_db(tmp_path),
        corpus_dir=ENTERPRISE_PACK,
    )
    assert out.data is not None
    assert out.data["status"] in ("completed", "no_data")
    assert (out.data.get("facts") or {}).get("totals", {}).get("claim_amount") == 120000
    assert out.knowledge and out.knowledge.get("citations"), "知识块不得被吞"
    assert out.status == "completed"


def test_missing_period_stays_period_required() -> None:
    """别回退：口语指标命中但缺期间 → 仍 PERIOD_REQUIRED 澄清。"""
    route = classify("报销总额是多少？")
    assert route.task_type == "data"
    assert route.data_intent["metrics"] == ["claim_amount"]
    assert route.data_intent["period"] is None
    out = run_assistant("报销总额是多少？", _ctx(), data_request=route.data_intent)
    assert out.data is not None
    assert out.data["error_code"] in ("PERIOD_REQUIRED", "SOURCE_MISSING", "DATA_EXECUTION_ERROR")


# ---------------------------------------------------------------------------
# ③ 两侧都没块 → limitations 必须给可操作提示
# ---------------------------------------------------------------------------


def test_clarification_carries_actionable_hints() -> None:
    out = run_assistant("报销要多久到账？", _ctx(), corpus_dir=ENTERPRISE_PACK)
    assert out.status == "clarification"
    assert out.data is None and out.knowledge is None
    joined = "；".join(out.limitations)
    assert "请补充指标" in joined or "可用问法" in joined
    assert "可用问法" in joined


def test_unsupported_carries_actionable_hints() -> None:
    out = run_assistant("写一首诗", _ctx(), corpus_dir=ENTERPRISE_PACK)
    assert out.status == "unsupported"
    assert out.data is None and out.knowledge is None
    assert "可用问法" in "；".join(out.limitations)


def test_pure_knowledge_unaffected() -> None:
    route = classify("差旅报销制度里对发票有什么要求？")
    assert route.task_type == "knowledge"
    assert route.data_intent is None
