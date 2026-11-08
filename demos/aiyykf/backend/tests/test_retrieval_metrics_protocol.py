"""T17 指标口径的测试 —— **定义必须被钉死**，否则报告里的数没人能复核。

计划 05 第 77 行给了��个具体的例子：

> 相关 A/B/C，top3 A/D/E 时 Hit=1、Recall=1/3、Precision=1/3、RR=1

那个例子是**判分口径的验收标准**。这里逐条实现并断言。

还要钉死三件容易糊弄的事：

1. **macro ≠ micro** —— 报告里必须两套都在，不能只报一个
2. **没测的报 None，不报 0** —— 同一条老规矩，新指标也要守
3. **top-k 与 rrf_k 不混称**
"""

from __future__ import annotations

import pytest

from aiyykf.improvement.retrieval_metrics import (
    METRIC_PROTOCOL,
    GoldChunk,
    RankedChunk,
    RetrievalCase,
    RetrievalScores,
    aggregate,
    covers,
    covers_by_union,
    score_case,
)


def _case(**kw) -> RetrievalCase:
    base = dict(
        case_id="c1",
        question="q",
        expected_doc_id="POL-A",
        gold_chunks=(
            GoldChunk(doc_id="POL-A", must_include=("甲",)),
            GoldChunk(doc_id="POL-A", must_include=("乙",)),
            GoldChunk(doc_id="POL-A", must_include=("丙",)),
        ),
    )
    base.update(kw)
    return RetrievalCase(**base)


def _chunk(cid: str, doc: str, text: str, rank: int, start=None, end=None):
    return RankedChunk(
        chunk_id=cid, doc_id=doc, text=text, rank=rank, start=start, end=end
    )


# --- 计划 05 的原例子 ---


def test_the_plans_worked_example_scores_exactly_as_written() -> None:
    """**「相关 A/B/C，top3 A/D/E 时 Hit=1、Recall=1/3、Precision=1/3、RR=1」**。

    逐条对照：
    - Hit：gold 文档 POL-A 在 top-3 里 -> 1
    - Recall：3 个 gold 单位，命中 1 个 -> 1/3
    - Precision：top-3 里相关块 1 个 -> 1/3
    - RR：相关块在第 1 位 -> 1
    """
    case = _case()
    ranked = [
        _chunk("POL-A#0", "POL-A", "甲", 1),
        _chunk("POL-D#0", "POL-D", "无关", 2),
        _chunk("POL-E#0", "POL-E", "无关", 3),
    ]
    s = score_case(case, ranked, k=3)
    assert s.hit == 1.0 or s.hit is True
    assert s.recall == pytest.approx(1 / 3)
    assert s.precision == pytest.approx(1 / 3)
    assert s.reciprocal_rank == pytest.approx(1.0)
    assert s.gold_found == 1
    assert s.gold_total == 3


def test_the_plans_example_precision_uses_the_returned_count_not_k() -> None:
    """**分母是实际返回块数** —— 只返回 2 块时除以 5 是凭空扣分。

    计划原例里 top3 恰好等于 k，看不出差别。
    这里返回 2 块：Precision 必须是 1/2 而不是 1/5。
    """
    case = _case()
    ranked = [
        _chunk("POL-A#0", "POL-A", "甲", 1),
        _chunk("POL-D#0", "POL-D", "无关", 2),
    ]
    s = score_case(case, ranked, k=5)
    assert s.retrieved == 2
    assert s.precision == pytest.approx(1 / 2)


# --- macro / micro ---


def test_macro_and_micro_are_reported_separately() -> None:
    """**两套口径都必须在报告里** —— 计划 05 要求写明分母。"""
    # 题 a 只有 1 个金标准单位且命中 -> recall 1.0
    a = score_case(
        _case(case_id="a", gold_chunks=(GoldChunk(doc_id="POL-A", must_include=("甲",)),)),
        [_chunk("POL-A#0", "POL-A", "甲", 1)],
    )
    # 题 b 只有 1 个金标准单位且没命中 -> recall 0.0
    b = score_case(
        _case(case_id="b", gold_chunks=(GoldChunk(doc_id="POL-B", must_include=("乙",)),)),
        [_chunk("POL-X#0", "POL-X", "无关", 1)],
    )
    agg = aggregate([a, b])
    assert "macro" in agg and "micro" in agg
    # 题 a 全对（1/1），题 b 全错（0/1）-> macro = 0.5
    assert agg["macro"]["recall@k"] == pytest.approx(0.5)
    # micro：命中 1 个单位 / 总共 2 个单位 -> 0.5
    assert agg["micro"]["recall@k"] == pytest.approx(0.5)


def test_macro_and_micro_differ_when_questions_have_different_anchor_counts() -> None:
    """**macro 与 micro 不是同一个数** —— 题目权重不同就会分开。

    题 a 有 3 个锚点、命中 1 个；题 b 有 1 个锚点、命中 1 个：
    macro = (1/3 + 1)/2 = 0.6667，micro = 2/4 = 0.5。
    """
    # 题 a：3 个锚点单位，命中 1 个 -> 1/3
    a_case = _case(
        case_id="a",
        gold_chunks=(
            GoldChunk(doc_id="POL-A", must_include=("甲",), source_start=0, source_end=5),
            GoldChunk(doc_id="POL-A", must_include=("乙",), source_start=10, source_end=15),
            GoldChunk(doc_id="POL-A", must_include=("丙",), source_start=20, source_end=25),
        ),
    )
    # 题 b：1 个锚点单位，命中 1 个 -> 1/1
    b_case = _case(
        case_id="b",
        gold_chunks=(
            GoldChunk(doc_id="POL-A", must_include=("甲",), source_start=30, source_end=35),
        ),
    )
    a = score_case(a_case, [_chunk("POL-A#0", "POL-A", "甲", 1, start=0, end=5)])
    b = score_case(b_case, [_chunk("POL-A#1", "POL-A", "甲", 1, start=30, end=35)])
    agg = aggregate([a, b])
    assert agg["macro"]["anchor_recall@k"] == pytest.approx((1 / 3 + 1.0) / 2)
    assert agg["micro"]["anchor_recall@k"] == pytest.approx(2 / 4)


def test_hit_and_mrr_have_the_same_macro_and_micro_value() -> None:
    """**这不是巧合，是定义使然** —— 但报告里要写清楚，别包装成两个指标。"""
    scores = [
        score_case(_case(case_id="a"), [_chunk("POL-A#0", "POL-A", "甲", 1)]),
        score_case(_case(case_id="b"), [_chunk("POL-X#0", "POL-X", "无关", 1)]),
    ]
    agg = aggregate(scores)
    assert agg["macro"]["hit_rate@k"] == agg["micro"]["hit_rate@k"]
    assert agg["macro"]["mrr@k"] == agg["micro"]["mrr@k"]


# --- 源区间锚点 ---


def test_an_anchor_is_covered_only_when_the_chunk_fully_contains_it() -> None:
    """**相交几个字符不算覆盖** —— 计划 05 原文。"""
    unit = GoldChunk(
        doc_id="POL-A", must_include=("甲",), source_start=100, source_end=200
    )
    # 只盖住一半
    partial = _chunk("POL-A#0", "POL-A", "甲", 1, start=100, end=150)
    # 完整盖住
    whole = _chunk("POL-A#1", "POL-A", "甲", 2, start=90, end=210)
    assert covers(unit, partial) is False
    assert covers(unit, whole) is True


def test_a_chunk_without_an_interval_cannot_cover_an_anchor() -> None:
    """**没有区间就判不了覆盖** —— 不猜。"""
    unit = GoldChunk(
        doc_id="POL-A", must_include=("甲",), source_start=100, source_end=200
    )
    assert covers(unit, _chunk("POL-A#0", "POL-A", "甲", 1)) is False


def test_the_top_k_union_can_cover_an_anchor_split_across_two_chunks() -> None:
    """**一条原文被切成两块，联合起来盖住也算覆盖** —— 这正是锚点口径的意义。"""
    unit = GoldChunk(
        doc_id="POL-A", must_include=("甲",), source_start=100, source_end=200
    )
    top = [
        _chunk("POL-A#0", "POL-A", "甲", 1, start=100, end=150),
        _chunk("POL-A#1", "POL-A", "乙", 2, start=150, end=200),
    ]
    assert covers_by_union(unit, top) is True
    assert covers_by_union(unit, top[:1]) is False


def test_anchor_recall_is_not_measured_without_anchors() -> None:
    """**没测报 None，不报 0** —— 报 0 读起来像「一条都没覆盖」。"""
    s = score_case(_case(), [_chunk("POL-A#0", "POL-A", "甲", 1)])
    assert s.anchor_total == 0
    agg = aggregate([s])
    assert agg["anchor_recall@k"] is None
    assert agg["macro"]["anchor_recall@k"] is None
    assert agg["micro"]["anchor_recall@k"] is None
    assert any("anchor" in n for n in agg["notes"]), agg["notes"]


# --- 碎片率 ---


def test_fragmentation_counts_a_source_interval_split_across_chunks() -> None:
    """**带源区间的单位被切开也要算碎片** —— 判据不只有关键词。"""
    unit = GoldChunk(
        doc_id="POL-A", must_include=("甲",), source_start=100, source_end=200
    )
    all_chunks = [
        _chunk("POL-A#0", "POL-A", "甲", 1, start=100, end=150),
        _chunk("POL-A#1", "POL-A", "乙", 2, start=150, end=200),
    ]
    s = score_case(_case(gold_chunks=(unit,)), all_chunks, all_chunks=all_chunks)
    assert s.fragmentation == 1.0


# --- 协议文本本身 ---


def test_the_metric_protocol_is_documented_in_the_module() -> None:
    """**定义必须写在代码里** —— 报告之外也要能查到每个数怎么算的。"""
    for key in (
        "hit@k",
        "recall@k",
        "anchor_recall@k",
        "precision@k",
        "mrr@k",
        "ndcg@k",
        "macro",
        "micro",
        "not_measured",
        "k_vs_rrf_k",
    ):
        assert key in METRIC_PROTOCOL, key
        assert METRIC_PROTOCOL[key].strip(), key


def test_the_protocol_states_that_top_k_and_rrf_k_are_different() -> None:
    assert "top-k" in METRIC_PROTOCOL["k_vs_rrf_k"]
    assert "rrf_k" in METRIC_PROTOCOL["k_vs_rrf_k"]


# --- 边界 ---


def test_a_case_with_no_gold_chunks_is_not_in_the_block_denominators() -> None:
    s = score_case(_case(gold_chunks=()), [_chunk("POL-X#0", "POL-X", "无关", 1)])
    agg = aggregate([s])
    assert agg["skipped"] == 1
    assert agg["cases"] == 1


def test_aggregate_of_nothing_still_reports_both_protocols() -> None:
    agg = aggregate([])
    assert agg["cases"] == 0
    assert agg["notes"] == ["no cases"]
    assert "macro" in agg and "micro" in agg
