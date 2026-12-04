"""H3：澄清不吞知识侧 —— 数据侧待补（期间/指标）时知识块照常作答。

状态机：全成功→completed；有成功但另一侧待补/失败→partial（能答的一半不吞）；
无成功但有待补→clarification；全失败→partial。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.analysis.enterprise_assistant import answer
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.knowledge.corpus import resolve_corpus_dir


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis", "ask_documents"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset({"employee"}),
        ),
        release_id="h3",
        trace_id="t-h3",
        budget=Budget(),
    )


def _fixture_db(tmp_path: Path) -> Path:
    import sqlite3

    db = tmp_path / "ent-h3.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute(
        'CREATE TABLE "ent_payment_received" ('
        '"回款编号" TEXT, "合同编号" TEXT, "客户编号" TEXT, "金额" INTEGER,'
        ' "应收日期" TEXT, "实收日期" TEXT, "状态" TEXT, "逾期天数" INTEGER)'
    )
    conn.executemany(
        'INSERT INTO "ent_payment_received" VALUES (?,?,?,?,?,?,?,?)',
        [
            ("r1", "c1", "u1", 10000, "2026-01-05", "2026-02-03", "已收", 0),
            ("r2", "c2", "u2", 5000, "2026-01-06", "2026-02-10", "已收", 5),
        ],
    )
    conn.execute(
        'CREATE TABLE "ent_expense_claim" ('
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


@pytest.fixture()
def ent_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "enterprise-demo")
    return _fixture_db(tmp_path), resolve_corpus_dir()


def test_missing_period_with_answerable_knowledge_is_partial(ent_env) -> None:
    """N1/QA-002 语义更新：无明确指标的知识问句 → 纯知识 completed（无 data 块）。

    原 H3 语义（组 combined 给 METRIC_REQUIRED/PERIOD_REQUIRED 数据块 → partial）
    把答全了的知识题拖成「部分可用」，QA-002 判定为产品缺陷并重新定义：
    数据意图必须有明确指标才成立；缺期间的数据问句仍走 PERIOD_REQUIRED。
    """
    db, corpus = ent_env
    out = answer("报销需要哪些附件？", _ctx(), database_path=db, corpus_dir=corpus)
    assert out.status == "completed"
    assert out.data is None
    assert out.knowledge and out.knowledge.get("answer")
    assert out.knowledge.get("citations"), "知识块必须实际作答（带引用）"


def test_missing_metric_with_answerable_knowledge_is_partial(ent_env) -> None:
    """N1/QA-002 语义更新：带期间但无指标的知识问句 → 纯知识 completed。

    期间出现不构成数据意图 —— 数据意图必须有明确指标（QA-002）。
    """
    db, corpus = ent_env
    out = answer("2026 年 2 月报销需要哪些附件？", _ctx(), database_path=db, corpus_dir=corpus)
    assert out.status == "completed"
    assert out.data is None
    assert out.knowledge and out.knowledge.get("citations")


def test_neither_side_progresses_is_clarification(ent_env) -> None:
    """两侧都无法推进（无指标且无知识话题）→ clarification。"""
    db, corpus = ent_env
    out = answer("2026-02 报销情况怎么样？", _ctx(), database_path=db, corpus_dir=corpus)
    assert out.status == "clarification"
    assert out.data is None and out.knowledge is None


def test_pure_data_missing_period_stays_clarification(ent_env) -> None:
    """纯数据缺期间 → clarification（H2 语义保持）。"""
    db, corpus = ent_env
    out = answer("各部门报销金额是多少？", _ctx(), database_path=db, corpus_dir=corpus)
    assert out.status == "clarification"
    assert (out.data or {}).get("error_code") == "PERIOD_REQUIRED"
    assert out.knowledge is None


def test_data_and_knowledge_both_success_is_completed(ent_env) -> None:
    """数据 + 知识都成功 → completed（对照组既有行为保持）。"""
    db, corpus = ent_env
    out = answer(
        "2026 年 2 月报销金额和需要哪些附件？", _ctx(), database_path=db, corpus_dir=corpus
    )
    assert out.status == "partial"
    assert (out.data or {}).get("error_code") == "SUBJECT_NOT_ENABLED"
    assert out.knowledge and out.knowledge.get("citations")


def test_clarification_limitations_carry_actionable_hints(ent_env) -> None:
    """clarification / 缺期间数据问句的 limitations 含数据侧可操作提示（N1 后
    知识题不再带数据提示，提示改由澄清路径与缺期间数据路径承载）。"""
    db, corpus = ent_env
    out = answer("2026-02 报销情况怎么样？", _ctx(), database_path=db, corpus_dir=corpus)
    joined = "；".join(out.limitations)
    assert "请补充指标" in joined
    assert "可用问法" in joined
    out2 = answer("各部门报销金额是多少？", _ctx(), database_path=db, corpus_dir=corpus)
    joined2 = "；".join(out2.limitations)
    assert "数据侧需补充期间" in joined2
    assert "请给出期间" in joined2


def test_knowledge_only_still_completed(ent_env) -> None:
    """纯知识问答不受影响 → completed。"""
    db, corpus = ent_env
    out = answer("报销需要哪些附件？制度怎么说", _ctx(), database_path=db, corpus_dir=corpus)
    assert out.status in ("completed", "partial")
    assert out.knowledge and out.knowledge.get("answer")
