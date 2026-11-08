"""A9: the rerank contract, tested on its own.

Plan 10 (T41) promised 'tests/test_rerank.py' and named it in the
acceptance command. The file never existed.

The reranker is the last stage before the model sees the candidates, so
it decides what the answer is built from. Two properties matter:

    **the scores must be real.** The protocol says so outright: "scores
    must be real -- do not invent placeholders". A reranker that returns
    a constant 1.0 would reorder nothing while looking like it worked,
    and the retrieval report would then claim a ranking stage that
    never happened.

    **ties must be stable.** If two candidates score the same, the
    original candidate order must be preserved -- otherwise the same
    query returns a different order on every run and the retrieval
    metrics become noise.

There is also an honesty requirement: the lexical reranker is an
offline baseline, and it must say so in its profile id. It is not an
API/neural reranker, and the profile id is the only place that fact
is recorded.
"""

from __future__ import annotations

import pytest

import pytest

from aiyykf.knowledge.rerank import LexicalOverlapReranker


def _rerank(query: str, items: list[tuple[str, str]]):
    return LexicalOverlapReranker().rerank(query, items)


# ---------------------------------------------------------------------------
# the profile says what it is
# ---------------------------------------------------------------------------


def test_the_reranker_names_its_profile() -> None:
    """profile_id 是「这一路排序到底做了什么」的唯一记录。"""
    assert LexicalOverlapReranker().profile_id == "lex-overlap-v1"


def test_the_profile_says_it_is_not_a_neural_reranker() -> None:
    """id 里必须能看出这是词面重叠，不是神经 rerank。

    简历上说「用了 rerank 模型」而实际是词面重叠 —— 这就是
    「把标签当成了事实」的另一种形态。
    """
    assert "lex" in LexicalOverlapReranker().profile_id
    assert "bge" not in LexicalOverlapReranker().profile_id
    assert "neural" not in LexicalOverlapReranker().profile_id


# ---------------------------------------------------------------------------
# the score is real
# ---------------------------------------------------------------------------


def test_a_full_overlap_scores_one() -> None:
    items = [("c1", "病假需要提交病假单")]
    scored = _rerank("病假需要提交病假单", items)
    assert scored[0][1] == 1.0


def test_a_candidate_with_no_overlap_scores_very_low() -> None:
    """毫无重合的候选得分必须**远低于**完全命中的候选。

    注意不是「恰好为 0」：默认切词是**字符 unigram + bigram**，
    「采购下单量统计」和「病假需要提交病假单」共用一个「单」字，
    所以得分是一个很小的非零值。

    这不是 bug，是「词面重叠」这个基线的固有性质 ——
    一个字符的偶然重合不该拿到和「整句命中」一样的分，
    但也不该被当成严格的 0。
    """
    items = [("c1", "采购下单量统计")]
    scored = _rerank("病假需要提交病假单", items)
    assert scored[0][1] < 0.1


def test_the_score_is_the_share_of_matched_query_tokens() -> None:
    """分数 = 命中的查询 token 数 / 查询 token 总数（按**去重后**的集合算）。

    这里的期望值不是拍脑袋写的，而是用**真实的切词器**算出来的：
    切词是字符 unigram + bigram，重复的 token 只算一次。
    """
    from aiyykf.knowledge.retrieval import _tokenize

    query = "病假年假调休加班"
    candidate = "病假 单"
    q_tokens = set(_tokenize(query))
    expected = len(q_tokens & set(_tokenize(candidate))) / len(q_tokens)
    assert expected == pytest.approx(3 / 14)

    scored = _rerank(query, [("c1", candidate)])
    assert scored[0][1] == pytest.approx(expected)


def test_the_score_uses_the_deduplicated_token_set() -> None:
    """重复词不加分 —— 否则一段话可以靠重复把分刷上去。"""
    once = _rerank("病假", [("c1", "病假")])[0][1]
    twice = _rerank("病假 病假 病假", [("c1", "病假")])[0][1]
    assert once == 1.0
    assert twice == 1.0


def test_a_larger_overlap_scores_higher() -> None:
    """重合越多分越高 —— 这是排序的前提。"""
    weak = _rerank("病假年假调休加班", [("c1", "病假 单")])[0][1]
    strong = _rerank("病假年假调休加班", [("c1", "病假 年假 调休 加班")])[0][1]
    assert strong > weak


def test_the_scores_are_not_all_the_same() -> None:
    """全都一样 = 没排序 = 这一层不存在。"""
    items = [
        ("c1", "病假需要提交病假单"),
        ("c2", "采购下单量"),
        ("c3", "年假申请流程"),
    ]
    scores = [s for _cid, s in _rerank("病假", items)]
    assert len(set(scores)) > 1


def test_the_scores_are_between_zero_and_one() -> None:
    items = [("c1", "病假"), ("c2", "病假年假调休加班")]
    for _cid, score in _rerank("病假年假调休加班", items):
        assert 0.0 <= score <= 1.0


# ---------------------------------------------------------------------------
# the ordering
# ---------------------------------------------------------------------------


def test_the_best_match_comes_first() -> None:
    items = [
        ("c1", "采购下单量统计"),
        ("c2", "病假需要提交病假单"),
    ]
    scored = _rerank("病假", items)
    assert scored[0][0] == "c2"


def test_every_candidate_is_returned() -> None:
    """排序不能丢候选 —— 丢一个就等于召回少了一个。"""
    items = [("c1", "病假"), ("c2", "年假"), ("c3", "调休")]
    scored = _rerank("病假", items)
    assert len(scored) == 3
    assert {cid for cid, _s in scored} == {"c1", "c2", "c3"}


def test_ties_keep_the_original_order() -> None:
    """同分必须保持原顺序 —— 否则同样的查询每次返回不同的顺序。"""
    items = [("c1", "完全无关"), ("c2", "完全无关"), ("c3", "完全无关")]
    scored = _rerank("病假", items)
    assert [cid for cid, _s in scored] == ["c1", "c2", "c3"]


def test_the_order_is_deterministic() -> None:
    items = [
        ("c1", "病假需要提交病假单"),
        ("c2", "病假"),
        ("c3", "病假申请"),
    ]
    first = [cid for cid, _s in _rerank("病假", items)]
    second = [cid for cid, _s in _rerank("病假", items)]
    assert first == second


# ---------------------------------------------------------------------------
# the degenerate cases
# ---------------------------------------------------------------------------


def test_an_empty_query_scores_everything_zero() -> None:
    """空查询没有词可以匹配 —— 全 0，且顺序不变。"""
    items = [("c1", "病假"), ("c2", "年假")]
    scored = _rerank("", items)
    assert all(score == 0.0 for _cid, score in scored)
    assert [cid for cid, _s in scored] == ["c1", "c2"]


def test_no_candidates_gives_no_scores() -> None:
    assert _rerank("病假", []) == []


def test_an_empty_candidate_text_scores_zero() -> None:
    """空文本不能崩。"""
    scored = _rerank("病假", [("c1", "")])
    assert scored[0][1] == 0.0


def test_a_candidate_matching_everything_still_scores_one() -> None:
    """分数不会超过 1 —— 重复词不能把分刷上去。"""
    items = [("c1", "病假 病假 病假 病假")]
    scored = _rerank("病假", items)
    assert scored[0][1] == 1.0
