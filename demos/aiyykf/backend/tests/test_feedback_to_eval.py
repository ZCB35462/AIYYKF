"""T55: 反馈 → 候选评测集 → 转正回归。

**核心断言**：
1. 三类新反馈各自路由到**正确的优化环节**
2. **候选 ≠ 回归** —— 没金标不许转正
3. 转正后写进回归集文件，**格式与开发集对齐**
4. 引用带标题路径
5. 拒答要分「没检索到」和「相关性不足」
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.improvement.eval_candidates import (
    CandidateEvalStore,
    CandidateStatus,
    FeedbackKind,
)


# --- 三类反馈路由到正确的环节 ---


@pytest.mark.parametrize(
    "kind,lane",
    [
        (FeedbackKind.CITATION_IRRELEVANT, "retrieval"),
        (FeedbackKind.CONTEXT_TRUNCATED, "chunking"),
        (FeedbackKind.WRONG_VERSION, "versioning"),
    ],
)
def test_each_feedback_kind_routes_to_its_own_lane(kind: FeedbackKind, lane: str) -> None:
    """**三类反馈必须指向三个不同的优化环节。**

    混在一起就只能「凭感觉改参数」——
    召回到但排序不对，该调 BM25；
    切片把条款劈碎了，该调 max_chars；
    版本选错了，该调 effective_range。
    """
    assert kind.optimization_lane == lane


def test_the_three_kinds_have_distinct_lanes() -> None:
    lanes = {k.optimization_lane for k in FeedbackKind}
    assert len(lanes) == 3, "三类反馈必须指向三个不同环节"


def test_each_feedback_kind_has_a_human_label() -> None:
    for k in FeedbackKind:
        assert k.label and not k.label.isascii(), "要有中文标签"


# --- 反馈 → 候选 ---


def test_a_feedback_becomes_a_candidate_case() -> None:
    store = CandidateEvalStore()
    case = store.add(
        question="退回的商品放哪里？",
        kind=FeedbackKind.CITATION_IRRELEVANT,
        source_feedback_id="fb-123",
    )
    assert case.status == CandidateStatus.PENDING
    assert case.optimization_lane == "retrieval"
    assert case.source_feedback_id == "fb-123"
    assert store.list_pending()


def test_the_same_feedback_does_not_create_duplicate_candidates() -> None:
    """**同一条反馈不重复建条目** —— 否则用户点十次人工工作量翻十倍。"""
    store = CandidateEvalStore()
    a = store.add(
        question="退回的商品放哪里？",
        kind=FeedbackKind.CITATION_IRRELEVANT,
        source_feedback_id="fb-1",
    )
    b = store.add(
        question="退回的商品放哪里？",
        kind=FeedbackKind.CITATION_IRRELEVANT,
        source_feedback_id="fb-2",
    )
    assert a.case_id == b.case_id
    assert len(store.list_all()) == 1


def test_an_empty_question_is_rejected() -> None:
    store = CandidateEvalStore()
    with pytest.raises(ValueError):
        store.add(question="  ", kind=FeedbackKind.CITATION_IRRELEVANT,
                  source_feedback_id="fb-1")


def test_candidates_can_be_listed_by_lane() -> None:
    store = CandidateEvalStore()
    store.add(question="q1", kind=FeedbackKind.CITATION_IRRELEVANT, source_feedback_id="f1")
    store.add(question="q2", kind=FeedbackKind.CONTEXT_TRUNCATED, source_feedback_id="f2")
    store.add(question="q3", kind=FeedbackKind.CITATION_IRRELEVANT, source_feedback_id="f3")
    assert len(store.list_by_lane("retrieval")) == 2
    assert len(store.list_by_lane("chunking")) == 1
    assert len(store.list_by_lane("versioning")) == 0


# --- 候选 ≠ 回归 ---


def test_a_pending_candidate_cannot_be_promoted(tmp_path: Path) -> None:
    """**未经确认的反馈不能直接进回归集。**"""
    store = CandidateEvalStore()
    case = store.add(
        question="q", kind=FeedbackKind.CITATION_IRRELEVANT, source_feedback_id="f1"
    )
    result = store.promote(case.case_id, regression_path=tmp_path / "reg.jsonl")
    assert result.promoted is False
    assert "确认" in result.reason
    assert not (tmp_path / "reg.jsonl").exists()


def test_a_confirmed_candidate_without_gold_cannot_be_promoted(tmp_path: Path) -> None:
    """**没有金标的用例算出来的分是假的** —— 不许进回归集。"""
    store = CandidateEvalStore()
    case = store.add(
        question="q", kind=FeedbackKind.CITATION_IRRELEVANT, source_feedback_id="f1"
    )
    store.confirm(case.case_id)   # 确认了，但没标金标
    result = store.promote(case.case_id, regression_path=tmp_path / "reg.jsonl")
    assert result.promoted is False
    assert "金标" in result.reason
    assert not (tmp_path / "reg.jsonl").exists()


def test_a_confirmed_candidate_with_gold_can_be_promoted(tmp_path: Path) -> None:
    """**确认 + 有金标 → 转正**，并写进回归集文件。"""
    store = CandidateEvalStore()
    case = store.add(
        question="退回的商品放哪里？",
        kind=FeedbackKind.CITATION_IRRELEVANT,
        source_feedback_id="f1",
    )
    store.confirm(
        case.case_id,
        gold_doc_ids=["POL-AFTER-008"],
        gold_chunks=[{"doc_id": "POL-AFTER-008", "must_include": ["待检"]}],
        reviewed_by="technical_reviewer",
    )
    result = store.promote(case.case_id, regression_path=tmp_path / "reg.jsonl")
    assert result.promoted is True, result.reason
    assert (tmp_path / "reg.jsonl").is_file()


def test_the_promoted_record_is_aligned_with_the_dev_suite_format(tmp_path: Path) -> None:
    """**转正记录格式与开发集对齐** —— 不用维护两套加载逻辑。"""
    import json

    store = CandidateEvalStore()
    case = store.add(
        question="q", kind=FeedbackKind.CITATION_IRRELEVANT, source_feedback_id="f1"
    )
    store.confirm(case.case_id, gold_doc_ids=["POL-AFTER-008"])
    store.promote(case.case_id, regression_path=tmp_path / "reg.jsonl")
    row = json.loads((tmp_path / "reg.jsonl").read_text(encoding="utf-8").strip())
    for key in ("case_id", "question", "gold_doc_ids", "gold_chunks"):
        assert key in row, key
    assert row["gold_doc_ids"] == ["POL-AFTER-008"]
    assert row["optimization_lane"] == "retrieval"


def test_promoting_twice_does_not_duplicate(tmp_path: Path) -> None:
    """**重复转正不产生重复行**。"""
    store = CandidateEvalStore()
    case = store.add(
        question="q", kind=FeedbackKind.CITATION_IRRELEVANT, source_feedback_id="f1"
    )
    store.confirm(case.case_id, gold_doc_ids=["POL-AFTER-008"])
    r1 = store.promote(case.case_id, regression_path=tmp_path / "reg.jsonl")
    r2 = store.promote(case.case_id, regression_path=tmp_path / "reg.jsonl")
    assert r1.promoted is True
    assert r2.promoted is False
    assert len((tmp_path / "reg.jsonl").read_text(encoding="utf-8").strip().splitlines()) == 1


def test_a_rejected_candidate_cannot_be_promoted(tmp_path: Path) -> None:
    """**否掉的不能转正**。"""
    store = CandidateEvalStore()
    case = store.add(
        question="q", kind=FeedbackKind.CITATION_IRRELEVANT, source_feedback_id="f1"
    )
    store.reject(case.case_id, note="不是真问题")
    result = store.promote(case.case_id, regression_path=tmp_path / "reg.jsonl")
    assert result.promoted is False


def test_a_rejection_is_also_recorded(tmp_path: Path) -> None:
    """**否掉的反馈也是数据** —— 同一条反复出现说明是系统性误判。"""
    store = CandidateEvalStore()
    case = store.add(
        question="q", kind=FeedbackKind.CITATION_IRRELEVANT, source_feedback_id="f1"
    )
    store.reject(case.case_id, note="不是真问题", reviewed_by="ops_east")
    got = store.get(case.case_id)
    assert got.status == CandidateStatus.REJECTED
    assert got.note == "不是真问题"
    assert got.reviewed_by == "ops_east"


def test_the_store_round_trips_through_disk(tmp_path: Path) -> None:
    """**候选池能落盘** —— CI 要归档它。"""
    store = CandidateEvalStore()
    case = store.add(
        question="q", kind=FeedbackKind.CONTEXT_TRUNCATED, source_feedback_id="f1"
    )
    store.confirm(case.case_id, gold_doc_ids=["POL-X"])
    path = store.save(tmp_path / "cands.jsonl")
    assert path.is_file()
    other = CandidateEvalStore()
    assert other.load(path) == 1
    got = other.list_all()[0]
    assert got.kind == FeedbackKind.CONTEXT_TRUNCATED
    assert got.gold_doc_ids == ("POL-X",)


# --- 答案侧：引用带标题路径 + 拒答给理由 ---


def test_a_citation_carries_the_heading_path() -> None:
    """**引用带标题路径** —— 读者能一眼看出「引的是哪一章哪一条」。

    **引用片段被切断是体验最差的问题之一**：
    只给一段文字，读者不知道它来自制度的哪个位置。
    """
    from pathlib import Path

    from aiyykf.knowledge.answer import answer_policy_question

    corpus = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"
    out = answer_policy_question("请病假连续两天需要什么材料？", corpus, ctx=None)
    assert out["citations"], out
    assert any(c.get("heading_path") for c in out["citations"]), out["citations"]


def test_the_no_answer_path_states_which_kind_of_refusal_it_is() -> None:
    """**拒答要说清是哪种拒答** —— 用户的下一步动作完全不同。

    「压根没检索到」→ 让用户改措辞
    「检索到了但相关性不足」→ 这是我们召回/排序的问题
    """
    from pathlib import Path

    from aiyykf.knowledge.answer import answer_policy_question

    corpus = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"
    out = answer_policy_question("食堂今天中午吃什么菜？", corpus, ctx=None)
    assert out["mode"] in ("no_answer", "needs_clarification"), out["mode"]
    assert out.get("refusal_reason") in (
        "no_candidate_retrieved", "insufficient_relevance"
    ), out
    assert out.get("refusal_detail"), out


def test_an_insufficient_relevance_refusal_says_it_is_a_recall_problem() -> None:
    """**「召回到了但不够相关」要说清这是召回/排序的问题**。"""
    from pathlib import Path

    from aiyykf.knowledge.answer import answer_policy_question

    corpus = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"
    out = answer_policy_question("食堂今天中午吃什么菜？", corpus, ctx=None)
    if out.get("refusal_reason") == "insufficient_relevance":
        detail = out["refusal_detail"]
        assert detail["candidate_count"] > 0, "召回到了候选"
        assert "best_coverage" in detail
        assert detail["hint"], "要告诉用户/运维下一步是什么"