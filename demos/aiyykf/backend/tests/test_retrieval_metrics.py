"""T50 检索层指标：单元测试（含边界）。

每个指标都要能回答"哪一层拖后腿"，所以边界必须钉死：
全对、全错、空结果、单结果、没标注的用例。
"""

from __future__ import annotations

from aiyykf.improvement.retrieval_metrics import (
    GoldChunk,
    RankedChunk,
    RetrievalCase,
    aggregate,
    score_case,
)


def _case(**kw) -> RetrievalCase:
    base = dict(
        case_id="c1",
        question="q",
        expected_doc_id="POL-LEAVE-002",
        gold_chunks=(GoldChunk(doc_id="POL-LEAVE-002", must_include=("连续两天", "证明材料")),),
    )
    base.update(kw)
    return RetrievalCase(**base)


def _chunk(cid, doc, text, rank) -> RankedChunk:
    return RankedChunk(chunk_id=cid, doc_id=doc, text=text, rank=rank)


# --- hit_rate@k ---


def test_hit_is_true_when_the_gold_doc_is_in_top_k() -> None:
    s = score_case(_case(), [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)])
    assert s.hit is True


def test_hit_is_false_when_the_gold_doc_is_absent() -> None:
    s = score_case(_case(), [_chunk("POL-X#0", "POL-X", "别的", 1)])
    assert s.hit is False


def test_hit_respects_the_k_cutoff() -> None:
    """金标排在第 6 位 —— k=5 时不算命中，k=6 时才算。"""
    ranked = [_chunk("POL-X#" + str(i), "POL-X", "别的", i + 1) for i in range(5)]
    ranked.append(_chunk("POL-LEAVE-002#9", "POL-LEAVE-002", "连续两天 证明材料", 6))
    assert score_case(_case(), ranked, k=5).hit is False
    assert score_case(_case(), ranked, k=6).hit is True


def test_an_acceptable_doc_counts_as_a_hit() -> None:
    c = _case(expected_doc_id=None, acceptable_doc_ids=("POL-LEAVE-002",))
    s = score_case(c, [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天", 1)])
    assert s.hit is True


# --- recall@k ---


def test_recall_is_one_when_the_gold_chunk_is_retrieved() -> None:
    s = score_case(
        _case(),
        [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)],
    )
    assert s.recall == 1.0
    assert s.gold_found == 1


def test_recall_is_zero_when_the_doc_is_right_but_the_chunk_is_wrong() -> None:
    """**这是本文件最重要的一条断言。**

    文档对了但块不对 —— 说明问题在**切分**，不在召回。
    没有块级标注的话，这条情况根本看不见。
    """
    s = score_case(
        _case(),
        [_chunk("POL-LEAVE-002#7", "POL-LEAVE-002", "与病假材料无关的条款", 1)],
    )
    assert s.hit is True   # 文档命中
    assert s.recall == 0.0  # 块没命中


def test_recall_counts_partial_coverage() -> None:
    c = _case(
        gold_chunks=(
            GoldChunk(doc_id="POL-A", must_include=("甲",)),
            GoldChunk(doc_id="POL-B", must_include=("乙",)),
        )
    )
    s = score_case(c, [_chunk("POL-A#0", "POL-A", "甲", 1)])
    assert s.recall == 0.5
    assert s.gold_total == 2


# --- mrr@k ---


def test_reciprocal_rank_is_one_at_position_one() -> None:
    s = score_case(_case(), [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)])
    assert s.reciprocal_rank == 1.0


def test_reciprocal_rank_decays_with_position() -> None:
    ranked = [_chunk("POL-X#0", "POL-X", "别的", 1)]
    ranked.append(_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 2))
    s = score_case(_case(), ranked)
    assert s.reciprocal_rank == 0.5


def test_reciprocal_rank_is_zero_when_never_found() -> None:
    s = score_case(_case(), [_chunk("POL-X#0", "POL-X", "别的", 1)])
    assert s.reciprocal_rank == 0.0


# --- ndcg@k ---


def test_ndcg_is_one_when_gold_ranks_first() -> None:
    s = score_case(_case(), [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)])
    assert s.ndcg == 1.0


def test_ndcg_drops_when_gold_ranks_later() -> None:
    ranked = [_chunk("POL-X#0", "POL-X", "别的", 1)]
    ranked.append(_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 2))
    s = score_case(_case(), ranked)
    assert 0.0 < s.ndcg < 1.0


# --- chunk_fragmentation_rate ---


def test_fragmentation_is_zero_when_the_clause_is_whole() -> None:
    all_chunks = [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)]
    s = score_case(_case(), all_chunks, all_chunks=all_chunks)
    assert s.fragmentation == 0.0


def test_fragmentation_is_one_when_the_clause_is_split() -> None:
    """条款被切成两块 —— 关键词分散在不同块里。"""
    all_chunks = [
        _chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "病假连续两天", 1),
        _chunk("POL-LEAVE-002#1", "POL-LEAVE-002", "需要提供证明材料", 2),
    ]
    s = score_case(_case(), all_chunks, all_chunks=all_chunks)
    assert s.fragmentation == 1.0


def test_fragmentation_is_not_computed_without_all_chunks() -> None:
    """不给全部块就不猜碎片率。"""
    s = score_case(_case(), [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天", 1)])
    assert s.fragmentation == 0.0


# --- citation_precision ---


def test_citation_precision_is_one_when_only_gold_is_cited() -> None:
    all_chunks = [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)]
    s = score_case(_case(), all_chunks, cited_chunk_ids=["POL-LEAVE-002#0"], all_chunks=all_chunks)
    assert s.cited_precision == 1.0


def test_citation_precision_is_half_when_half_the_citations_are_gold() -> None:
    all_chunks = [
        _chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1),
        _chunk("POL-X#0", "POL-X", "别的", 2),
    ]
    s = score_case(
        _case(),
        all_chunks,
        cited_chunk_ids=["POL-LEAVE-002#0", "POL-X#0"],
        all_chunks=all_chunks,
    )
    assert s.cited_precision == 0.5


# --- 边界 ---


def test_an_empty_result_scores_zero_everything() -> None:
    s = score_case(_case(), [])
    assert s.hit is False
    assert s.recall == 0.0
    assert s.reciprocal_rank == 0.0
    assert s.ndcg == 0.0


def test_a_single_result_is_handled() -> None:
    s = score_case(_case(), [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)])
    assert s.hit is True
    assert s.recall == 1.0


def test_k_must_be_positive() -> None:
    import pytest

    with pytest.raises(ValueError):
        score_case(_case(), [], k=0)


# --- 汇总的诚实性 ---


def test_aggregate_excludes_unannotated_cases_from_block_denominators() -> None:
    """没有块级标注的用例**不计入 recall 分母** —— 不能拿 0 充数。"""
    a = score_case(_case(), [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)])
    b = score_case(_case(case_id="c2", gold_chunks=()), [_chunk("POL-X#0", "POL-X", "别的", 1)])
    agg = aggregate([a, b])
    assert agg["cases"] == 2
    assert agg["skipped"] == 1
    assert agg["recall@k"] == 1.0
    assert agg["notes"], agg


def test_aggregate_of_nothing_says_so() -> None:
    agg = aggregate([])
    assert agg["cases"] == 0
    assert agg["notes"] == ["no cases"]


def test_aggregate_reports_the_block_metrics_separately() -> None:
    a = score_case(_case(), [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)])
    agg = aggregate([a])
    for key in (
        "hit_rate@k",
        "recall@k",
        "mrr@k",
        "ndcg@k",
        "chunk_fragmentation_rate",
        "citation_precision",
    ):
        assert key in agg, key



def test_an_unmeasured_metric_is_none_not_zero() -> None:
    """**没测的指标必须报 None，不能报 0。**

    报 0 读起来像"端到端引用的块全是错的"，
    实际只是"这一层没测引用精度"。
    这是 T45 gate policy 那次撒谎的同一个坑，必须钉死。
    """
    a = score_case(_case(), [_chunk("POL-LEAVE-002#0", "POL-LEAVE-002", "连续两天 证明材料", 1)])
    assert a.cited_precision is None
    agg = aggregate([a])
    assert agg["citation_precision"] is None


def test_a_measured_zero_is_still_zero() -> None:
    """测了就是 0 —— 不能把"测了等于 0"和"没测"混为一谈。"""
    all_chunks = [_chunk("POL-X#0", "POL-X", "别的", 1)]
    a = score_case(
        _case(),
        all_chunks,
        cited_chunk_ids=["POL-X#0"],
        all_chunks=all_chunks,
    )
    assert a.cited_precision == 0.0
    agg = aggregate([a])
    assert agg["citation_precision"] == 0.0
