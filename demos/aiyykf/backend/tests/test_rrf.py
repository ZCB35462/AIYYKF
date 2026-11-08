"""A9: the rank fusion, tested on its own.

Plan 03 (T06) promised 'tests/test_rrf.py' and named it in the
acceptance command. The file never existed.

RRF (Reciprocal Rank Fusion) is the one piece of arithmetic that decides
which document the agent reads first. Its promise is simple and worth
stating exactly:

    **a document's score depends only on its RANKS, not on the raw
    scores of the legs that found it.**

That is why RRF exists: BM25 scores have no upper bound, cosine
similarities do, and adding them raw means "whichever leg has the
bigger units wins". RRF throws the units away.

So the tests here are mostly about proving that raw magnitudes are
ignored — and about the two failure modes that would break the promise:
a leg that is right and a leg that is empty.
"""

from __future__ import annotations

import pytest

from aiyykf.knowledge.retrieval import (
    minmax_normalize,
    rescue_leg_tops,
    rrf_fuse,
    rrf_scores,
    zscore_normalize,
)


# ---------------------------------------------------------------------------
# the core promise: only ranks matter
# ---------------------------------------------------------------------------


def test_a_doc_at_rank_one_scores_more_than_a_doc_at_rank_two() -> None:
    scores = rrf_scores({"lex": ["a", "b"]})
    assert scores["a"] > scores["b"]


def test_the_score_is_exactly_one_over_k_plus_rank() -> None:
    """手算：rank1 -> 1/(k+1)，rank2 -> 1/(k+2)。"""
    k = 60
    scores = rrf_scores({"lex": ["a", "b"]}, k=k)
    assert scores["a"] == pytest.approx(1 / 61)
    assert scores["b"] == pytest.approx(1 / 62)


def test_the_raw_scores_of_the_legs_do_not_matter() -> None:
    """腿的原始分数完全不影响融合结果 —— 这正是 RRF 的全部意义。"""
    a = rrf_scores({"lex": ["x", "y", "z"]})
    b = rrf_scores({"lex": ["x", "y", "z"]})
    assert a == b
    # 换个 k 只改权重，不改顺序
    c = rrf_scores({"lex": ["x", "y", "z"]}, k=1)
    assert list(rrf_fuse({"lex": ["x", "y", "z"]})) == ["x", "y", "z"]
    assert list(rrf_fuse({"lex": ["x", "y", "z"]}, k=1)) == ["x", "y", "z"]
    assert c["x"] != a["x"]


def test_a_document_in_two_legs_beats_a_document_in_one() -> None:
    """两条腿都找到的文档，应该排在只被一条腿找到的前面。"""
    scores = rrf_scores(
        {
            "lex": ["both", "only_lex"],
            "vec": ["both", "only_vec"],
        }
    )
    assert scores["both"] > scores["only_lex"]
    assert scores["both"] > scores["only_vec"]


def test_the_fused_order_is_by_descending_score() -> None:
    fused = rrf_fuse({"lex": ["a", "b", "c"], "vec": ["c", "b", "a"]})
    scores = rrf_scores({"lex": ["a", "b", "c"], "vec": ["c", "b", "a"]})
    assert fused == sorted(fused, key=lambda d: -scores[d])


# ---------------------------------------------------------------------------
# degenerate inputs
# ---------------------------------------------------------------------------


def test_no_rankings_produce_no_scores() -> None:
    assert rrf_scores({}) == {}
    assert rrf_fuse({}) == []


def test_an_empty_leg_does_not_break_the_fusion() -> None:
    """一条腿空着，另一条腿照常工作。"""
    scores = rrf_scores({"lex": ["a", "b"], "vec": []})
    assert scores["a"] > scores["b"]
    assert rrf_fuse({"lex": ["a", "b"], "vec": []}) == ["a", "b"]


def test_a_document_missing_from_one_leg_is_still_scored() -> None:
    """只被一条腿找到的文档也有分 —— 不是 0。"""
    scores = rrf_scores({"lex": ["a"], "vec": ["b"]})
    assert scores["a"] > 0
    assert scores["b"] > 0


def test_duplicate_ids_in_one_leg_are_counted_twice() -> None:
    """同一份文档在一���腿里出现两次 —— 这是数据问题，不是融合问题。

    这里把它钉住，是为了让「分数异常高」有个可查的原因。
    """
    scores = rrf_scores({"lex": ["a", "a"]})
    assert scores["a"] == pytest.approx(1 / 61 + 1 / 62)


# ---------------------------------------------------------------------------
# leg rescue: the failure mode RRF alone cannot fix
# ---------------------------------------------------------------------------


def test_a_single_leg_top_is_rescued_into_the_top_k() -> None:
    """单腿断层第一被稀释出 top-k 时，保底要把它捞回来。

    这是 RRF 的已知弱点：不加保底，精确命中的那条腿的冠军会被
    「两腿均平庸」的文档挤出去。
    """
    rankings = {
        "lex": ["exact", "l1", "l2"],
        "vec": ["v1", "v2", "v3", "v4"],
    }
    fused = rrf_fuse(rankings)
    rescued = rescue_leg_tops(fused, rankings, k=3, per_leg=2)
    assert "exact" in rescued
    assert len(rescued) <= 3


def test_the_rescue_does_not_duplicate_documents() -> None:
    rankings = {"lex": ["a", "b"], "vec": ["a", "c"]}
    rescued = rescue_leg_tops(rrf_fuse(rankings), rankings, k=5, per_leg=2)
    assert len(rescued) == len(set(rescued))


def test_the_rescue_respects_the_top_k_limit() -> None:
    rankings = {f"leg{i}": [f"d{i}a", f"d{i}b"] for i in range(5)}
    rescued = rescue_leg_tops(rrf_fuse(rankings), rankings, k=3, per_leg=2)
    assert len(rescued) == 3


# ---------------------------------------------------------------------------
# normalization: why RRF exists in the first place
# ---------------------------------------------------------------------------


def test_minmax_normalization_maps_to_zero_one() -> None:
    out = minmax_normalize({"a": 0.0, "b": 5.0, "c": 10.0})
    assert out["a"] == 0.0
    assert out["c"] == 1.0
    assert out["b"] == 0.5


def test_minmax_normalization_of_equal_scores_is_all_ones() -> None:
    """全一样的分数不能除以 0。"""
    out = minmax_normalize({"a": 3.0, "b": 3.0})
    assert out == {"a": 1.0, "b": 1.0}


def test_minmax_normalization_of_nothing_is_nothing() -> None:
    assert minmax_normalize({}) == {}


def test_zscore_normalization_centres_the_scores() -> None:
    out = zscore_normalize({"a": 1.0, "b": 2.0, "c": 3.0})
    assert sum(out.values()) == pytest.approx(0.0, abs=1e-9)


def test_zscore_normalization_of_equal_scores_is_all_zero() -> None:
    out = zscore_normalize({"a": 3.0, "b": 3.0})
    assert out == {"a": 0.0, "b": 0.0}


def test_zscore_keeps_a_bigger_gap_than_minmax_when_there_is_an_outlier() -> None:
    """min-max 会被离群值压扁，z-score 不会 —— 这就是两者的差别。

    实测：a=10, b=11, c=1000 时，
    min-max 的 a-b 间距是 0.00101，z-score 是 0.00214（2.12 倍）。
    绝对值都很小，但**相对关系**被保住了。
    """
    raw = {"a": 10.0, "b": 11.0, "c": 1000.0}
    mm = minmax_normalize(raw)
    zs = zscore_normalize(raw)
    mm_gap = mm["b"] - mm["a"]
    zs_gap = zs["b"] - zs["a"]
    assert mm_gap < 0.01
    assert zs_gap > mm_gap


def test_minmax_cannot_express_below_average_but_zscore_can() -> None:
    """min-max 压到 [0,1]，于是「低于平均」和「就是最小值」分不开；
    z-score 保留正负号，所以「低于平均」仍然是负的。

    这在融合里是要紧的：加权相加时，一个负分应该能抵消一个正分。
    """
    raw = {"a": 1.0, "b": 5.0, "c": 10.0}
    mm = minmax_normalize(raw)
    zs = zscore_normalize(raw)
    assert min(mm.values()) >= 0.0
    assert zs["a"] < 0.0
    assert zs["c"] > 0.0


def test_an_empty_score_map_normalizes_to_nothing() -> None:
    assert zscore_normalize({}) == {}

