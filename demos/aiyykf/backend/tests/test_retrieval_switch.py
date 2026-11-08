"""T55: 检索配置切换的回归门禁。

**核心主张**：调参最危险的动作不是调不出好结果，
而是**调出一个看起来更好、实际把别的场景搞坏了的结果**。

所以门禁必须**逐条用例**对比 ——
单看平均分涨了 0.01 就切，很可能只是某一条暴涨把平均值抬起来了，
而另外十几条悄悄掉了。
"""

from __future__ import annotations

from pathlib import Path

from aiyykf.improvement.retrieval_switch import (
    evaluate_regression,
    profile_from_overrides,
)


# --- 门禁语义 ---


def test_a_config_with_a_regressed_case_is_rejected() -> None:
    """**任何一条用例退化就拒绝** —— 不能只看平均分。"""
    verdict = evaluate_regression(
        baseline=[("c1", "q1", 1.0), ("c2", "q2", 1.0), ("c3", "q3", 1.0)],
        candidate=[("c1", "q1", 1.0), ("c2", "q2", 0.5), ("c3", "q3", 1.0)],
    )
    assert verdict.allowed is False
    assert len(verdict.regressed_cases) == 1
    assert verdict.regressed_cases[0].case_id == "c2"
    assert verdict.regressed_cases[0].delta == -0.5
    assert "c2" in verdict.reason


def test_a_config_with_no_regression_and_a_better_average_is_allowed() -> None:
    """**无退化 + 平均分改善 → 放行**。"""
    verdict = evaluate_regression(
        baseline=[("c1", "q1", 0.8), ("c2", "q2", 0.8)],
        candidate=[("c1", "q1", 0.9), ("c2", "q2", 0.9)],
    )
    assert verdict.allowed is True, verdict.reason
    assert len(verdict.improved_cases) == 2
    assert verdict.candidate_score > verdict.baseline_score


def test_a_config_with_no_regression_and_no_gain_is_rejected() -> None:
    """**没收益就不该切** —— 平平的配置不值得冒风险。"""
    verdict = evaluate_regression(
        baseline=[("c1", "q1", 0.8), ("c2", "q2", 0.8)],
        candidate=[("c1", "q1", 0.8), ("c2", "q2", 0.8)],
    )
    assert verdict.allowed is False
    assert "没收益" in verdict.reason


def test_a_missing_baseline_case_is_rejected() -> None:
    """**候选少跑了一条用例就拒绝** —— 用例被漏掉了，没法比。"""
    verdict = evaluate_regression(
        baseline=[("c1", "q1", 1.0), ("c2", "q2", 1.0)],
        candidate=[("c1", "q1", 1.0)],
    )
    assert verdict.allowed is False
    assert "c2" in verdict.reason


def test_an_empty_baseline_is_rejected() -> None:
    """**没有基线 → 没法判断退化 → 拒绝**。"""
    verdict = evaluate_regression(baseline=[], candidate=[])
    assert verdict.allowed is False


def test_the_regression_budget_is_configurable() -> None:
    """**允许几条退化是可配的** —— 但默认是 0。

    注意：**放宽退化条数不等于放宽收益要求** ——
    即使允许退化的条数够，平均分还是要真的涨。
    这两条是**独立**的门：

    - 退化条数上限：控制「有多少条变差了」
    - 收益下限：控制「整体是不是真的变好了」

    只放宽前者不收紧后者，等于允许「换个更差的配置」 ——
    那种切换不如不切。
    """
    base = [("c1", "q1", 1.0), ("c2", "q2", 1.0), ("c3", "q3", 1.0)]
    # 一条退化，但另两条涨得更多 —— 平均分是涨的
    cand = [("c1", "q1", 0.9), ("c2", "q2", 1.0), ("c3", "q3", 1.0)]
    strict = evaluate_regression(baseline=base, candidate=cand)
    assert strict.allowed is False, "默认不允许任何退化"
    assert len(strict.regressed_cases) == 1

    # 放宽到 1 条：退化条数这条门过了，但平均分没涨 —— 仍然拒绝
    loosened = evaluate_regression(baseline=base, candidate=cand, max_regressions=1)
    assert loosened.allowed is False
    assert "没收益" in loosened.reason

    # 两条门都过才放行
    good = evaluate_regression(
        baseline=base,
        candidate=[("c1", "q1", 0.9), ("c2", "q2", 1.0), ("c3", "q3", 1.0)],
        max_regressions=1,
        min_score_delta=-1.0,
    )
    assert good.allowed is True, good.reason


# --- 配置解析 ---


def test_an_unknown_config_key_is_rejected() -> None:
    """**未知键直接报错**，不静默忽略 ——
    静默忽略会让人以为切换生效了。
    """
    import pytest

    with pytest.raises(ValueError):
        profile_from_overrides({"not_a_key": 1})


def test_a_valid_config_becomes_a_profile() -> None:
    from aiyykf.knowledge.pipeline import RetrievalProfile

    p = profile_from_overrides({"tokenizer": "unigram", "bm25_k1": 1.2})
    assert isinstance(p, RetrievalProfile)
    assert p.tokenizer == "unigram"
    assert p.bm25_k1 == 1.2


# --- 真实回归跑一遍 ---


def test_switching_to_a_worse_tokenizer_is_blocked_by_the_real_regression() -> None:
    """**真跑一遍回归**：切到已知的差配置（词典分词）必须被挡。

    T53 实测：词典分词 Recall 0.9444 / keyword 0.9074，
    明显差于 bigram 的 1.0000。
    """
    from dataclasses import replace

    from aiyykf.core.assets import corpus_dir, eval_root
    from aiyykf.improvement.retrieval_eval import load_retrieval_cases
    from aiyykf.improvement.retrieval_switch import gate_config_switch
    from aiyykf.knowledge.pipeline import PROFILE_E0

    cases = load_retrieval_cases(eval_root(), filename="rag_dev_cases.json")
    verdict = gate_config_switch(
        corpus_dir=corpus_dir(),
        cases=cases,
        baseline=PROFILE_E0,
        candidate=replace(PROFILE_E0, tokenizer="keyword"),
    )
    assert verdict.allowed is False, verdict.as_dict()
    assert verdict.regressed_cases, "必须指出是哪几条退化了"


# --- T55 修的 bug：E0 模式以前把 profile 里的参数全丢了 ---


def test_e0_mode_honours_the_profile_bm25_parameters() -> None:
    """**E0 以前把 profile 里的 k1/b/tokenizer 全丢了** —— 每次都用默认值。

    **这是个会骗人的 bug**：它让「参数扫描」扫的其实是同一个配置，
    结论必然是「参数之间没差别」。

    T53 的报告里写着「9 组 (k1,b) 组合指标完全相同」，
    那个结论**是假象** —— 参数压根没生效。
    """
    from dataclasses import replace

    from aiyykf.core.assets import corpus_dir
    from aiyykf.knowledge.chunking_config import load_chunking_config
    from aiyykf.knowledge.corpus import load_corpus
    from aiyykf.knowledge.pipeline import PROFILE_E0, hybrid_retrieve
    from aiyykf.knowledge.splitters import chunk_by_strategy

    docs = load_corpus(corpus_dir())
    cfg = load_chunking_config()
    chunks: list = []
    for d in docs:
        chunks.extend(chunk_by_strategy(d, cfg.default))

    q = "请病假连续两天需要什么材料？"

    def _scores(profile):
        return [
            (h.chunk_id, round(h.score, 4))
            for h in hybrid_retrieve(q, chunks, profile, k=5)
        ]

    base = _scores(PROFILE_E0)
    other_k1 = _scores(replace(PROFILE_E0, bm25_k1=0.9))
    other_tok = _scores(replace(PROFILE_E0, tokenizer="unigram"))

    assert base != other_k1, "改 k1 必须真的改变分数"
    assert base != other_tok, "改分词策略必须真的改变分数"


def test_a_dictionary_tokenizer_without_a_lexicon_raises_instead_of_degrading() -> None:
    """**没有词典就报错，不静默降级** —— 降级了就测不出这个策略到底行不行。"""
    from dataclasses import replace

    from aiyykf.core.assets import corpus_dir
    from aiyykf.knowledge.chunking_config import load_chunking_config
    from aiyykf.knowledge.corpus import load_corpus
    from aiyykf.knowledge.pipeline import PROFILE_E0, hybrid_retrieve
    from aiyykf.knowledge.splitters import chunk_by_strategy

    import pytest

    docs = load_corpus(corpus_dir())
    cfg = load_chunking_config()
    chunks: list = []
    for d in docs:
        chunks.extend(chunk_by_strategy(d, cfg.default))

    with pytest.raises(ValueError):
        hybrid_retrieve(
            "请病假需要什么材料？",
            chunks,
            replace(PROFILE_E0, tokenizer="maxmatch"),
            k=5,
        )