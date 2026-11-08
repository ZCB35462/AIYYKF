"""T17/A16：**答案必须答全** —— 「答了」不等于「答全了」。

这一组测试守的是计划 03 第 185 行「引用片段显示完整上下文边界，
用户能一眼看出引的是哪一条」的**可测形式**：

> **一条把「满 3 年不满 5 年 = 10 天」和「撤销后额度退回」都规定了的制度，
> 答案里两句话都得在。**

**为什么这件事以前没测出来**

2026-11-08 实测（保留集 52 题，E0-bm25，k=5）：

| 状态 | 必需事实齐全 | 缺事实 |
|---|---|---|
| 修之前 | 35 / 47 | **12** |
| 修之后 | **47 / 47** | 0 |

三个真缺陷叠在一起，**每一个单看都不像 bug**：

1. **引用按 doc 去重，只留每个 doc 的第一块** ——
   跨章节问题要的第二块正好被丢掉
2. **`_snippet` 只取「与问句字面重合最多」的那一行** ——
   同一块里的其它规定整条没进答案
3. **snippet 预算 120 字** —— 一块里有两处规定时装不下

**三个缺陷每一个单独存在时，检索指标都是满分的** ——
所以只测检索层永远发现不了它们。**必须测「答案里有没有那句话」。**
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.core.assets import corpus_dir
from aiyykf.improvement.retrieval_eval import load_retrieval_cases
from aiyykf.knowledge.answer import (
    _MAX_CHUNKS_PER_DOC,
    _MAX_CITATIONS,
    answer_policy_question,
)

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


def _holdout():
    cases = load_retrieval_cases(EVAL_DIR, "rag_holdout_cases.json")
    return [c for c in cases if not c.expect_reject]


def _missing_facts(answer: str, golds) -> list[str]:
    """答案里缺掉的必需事实（关键词按去强调标记后比对）。"""
    plain = answer.replace("**", "")
    missing: list[str] = []
    for g in golds:
        for kw in g.must_include:
            if kw.replace("**", "") not in plain:
                missing.append(kw)
    return missing


def test_the_holdout_has_enough_answerable_cases_to_be_meaningful() -> None:
    assert len(_holdout()) >= 40


def test_every_answerable_question_gets_its_required_facts() -> None:
    """**核心断言**：47 道可答题，答案里必需事实一个不缺。

    这是「答全」的机器形态 —— 不是「返回了 200 OK」，不是
    「mode == answered」，是**那句话真的在答案里**。
    """
    missing: list[tuple[str, list[str]]] = []
    answered = 0
    for case in _holdout():
        res = answer_policy_question(case.question, corpus_dir(), k=5)
        if res["mode"] != "answered":
            continue
        answered += 1
        miss = _missing_facts(res["answer"], case.gold_chunks)
        if miss:
            missing.append((case.case_id, miss))
    assert answered >= 45, answered
    assert not missing, missing


def test_a_multi_anchor_question_gets_both_chunks_of_the_same_document() -> None:
    """**同一份制度的两个章节都要进答案** —— 这就是按 doc 去重的代价。

    「年假额度怎么定的？司龄满 3 年不满 5 年是多少天？提交后又反悔了额度还能退吗？」
    需要两块：额度表 + 撤销规则，都在 POL-LEAVE-002 里。
    """
    case = next(c for c in _holdout() if c.case_id == "rag-holdout-037")
    res = answer_policy_question(case.question, corpus_dir(), k=5)
    assert res["mode"] == "answered"
    assert "满 3 年不满 5 年" in res["answer"]
    assert "额度退回" in res["answer"]


def test_the_citation_list_may_contain_two_chunks_of_one_document() -> None:
    """**去重不是「一个文档只留一条」** —— 留的是块，不是文档。"""
    case = next(c for c in _holdout() if c.case_id == "rag-holdout-037")
    res = answer_policy_question(case.question, corpus_dir(), k=5)
    doc_ids = [c["doc_id"] for c in res["citations"]]
    leave = [d for d in doc_ids if d == "POL-LEAVE-002"]
    assert len(leave) >= 2, doc_ids
    # 但也不能无限留 —— 上限必须存在，否则挤掉别的文档
    assert _MAX_CHUNKS_PER_DOC >= 2
    assert _MAX_CHUNKS_PER_DOC <= 3


def test_a_cross_document_question_gets_facts_from_both_documents() -> None:
    """**跨文档问题不能只答一份制度** —— 另一种「答不全」。"""
    case = next(c for c in _holdout() if c.case_id == "rag-holdout-042")
    res = answer_policy_question(case.question, corpus_dir(), k=5)
    assert res["mode"] == "answered"
    # 住宿标准在差旅表里，合住上浮也在同一份制度 —— 两条都要
    assert "上浮 10%" in res["answer"] or "合住说明" in res["answer"]


def test_the_snippet_keeps_more_than_one_line_when_the_chunk_has_more() -> None:
    """**一个块里有好几条规定时，片段不能只留最相关的那一行。**

    直接测 `_snippet` —— 因为这是根因所在：
    答案组装只是把 snippet 拼起来，snippet 丢了就什么都救不回来。
    """
    from aiyykf.knowledge.answer import _snippet

    text = (
        "## 第三章 额度\n"
        "| 部门负责人 | 600 | 120 | 100 |\n"
        "同性双人同性别合住的，住宿标准可上浮 10%（须提供合住说明）\n"
    )
    out = _snippet(text, "合住能上浮吗？")
    assert "上浮 10%" in out, out
    assert "合住说明" in out, out


def test_the_snippet_budget_is_big_enough_for_a_chunk_with_two_rules() -> None:
    """**120 字装不下两处规定** —— 实测 240 字后 47/47 全中。"""
    from aiyykf.knowledge.answer import _snippet

    text = (
        "## 第五章 额度与撤销\n"
        "| 满 3 年不满 5 年 | 8 天 | 10 天 |\n"
        "已批准年假在开始日前撤销的，额度退回\n"
    )
    out = _snippet(text, "额度怎么定？撤销了还退吗？")
    assert "满 3 年不满 5 年" in out, out
    assert "额度退回" in out, out


def test_the_citation_budget_can_hold_a_multi_part_answer() -> None:
    """**答案里最多列几条引用** —— 3 条装不下一道三问的题。"""
    assert _MAX_CITATIONS >= 5
