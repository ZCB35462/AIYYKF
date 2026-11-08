"""T53 召回与排序调优测试。

守四件事：
1. **E0–E3 常量行为不变**（600 基线不炸）
2. 网格每一行都**可复现**，且**更差的行必须留着**
3. RRF 的尺度不变性是**可证明的**（不是靠嘴说）
4. 中文分词策略的差异**有量化说明**（不是「感觉更好」）
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from aiyykf.core.assets import corpus_dir
from aiyykf.improvement.retrieval_eval import load_retrieval_cases
from aiyykf.improvement.retrieval_tuner import (
    build_grid,
    grid_to_markdown,
    run_retrieval_grid,
)
from aiyykf.knowledge.fusion import (
    minmax_normalize,
    monotone_transform_check,
    weighted_fuse,
    zscore_normalize,
)
from aiyykf.knowledge.pipeline import (
    PROFILE_E0,
    PROFILE_E1,
    PROFILE_E2,
    PROFILE_E3,
    hybrid_retrieve,
)
from aiyykf.knowledge.retrieval import (
    BM25Index,
    TOKENIZERS,
    build_lexicon,
    tokenize,
)
from aiyykf.improvement.retrieval_tuner import _chunks

BACKEND = Path(__file__).resolve().parents[1]
EVAL_DIR = BACKEND.parent / "eval"


def _cases():
    return load_retrieval_cases(EVAL_DIR, filename="rag_dev_cases.json")


# --- 向后兼容：E0–E3 常量不变 ---


def test_the_existing_profile_constants_are_unchanged() -> None:
    """**E0/E1/E2/E3 常量行为不变** —— 600 基线不炸。"""
    assert PROFILE_E0.mode == "E0"
    assert PROFILE_E0.embedding_profile is None
    assert PROFILE_E1.embedding_profile == "hash-v1"
    assert PROFILE_E2.mode == "E2"
    assert PROFILE_E3.rerank_profile == "lex-overlap-v1"
    # 新参数的默认值必须等于原参数
    assert PROFILE_E0.bm25_k1 == 1.5
    assert PROFILE_E0.bm25_b == 0.75
    assert PROFILE_E0.tokenizer == "bigram"
    assert PROFILE_E0.rrf_k == 60
    assert PROFILE_E0.fusion == "rrf"


def test_the_default_profile_behaves_exactly_as_before() -> None:
    """默认 profile 的检索结果与旧行为一致（bigram + k1=1.5 + b=0.75）。"""
    chunks = _chunks(__import__("aiyykf.knowledge.corpus", fromlist=["load_corpus"]).load_corpus(corpus_dir()))
    hits = hybrid_retrieve("病假连续两天需要什么材料", chunks, PROFILE_E0, k=5)
    assert hits
    assert hits[0].doc_id == "POL-LEAVE-002"
    # 分数必须是真的 BM25 分数（不是归一化后的）
    assert hits[0].score > 1.0


# --- 中文分词策略 ---


def test_the_tokenizer_strategies_are_all_implemented() -> None:
    assert set(TOKENIZERS) == {"bigram", "unigram", "maxmatch", "keyword"}
    assert tokenize("病假连续两天", "bigram") == ["病", "假", "连", "续", "两", "天", "病假", "假连", "连续", "续两", "两天"]
    assert tokenize("病假连续两天", "unigram") == ["病", "假", "连", "续", "两", "天"]


def test_a_dictionary_strategy_without_a_lexicon_raises() -> None:
    """**不静默退化** —— 退化成单字会让对比结果失去意义。"""
    import pytest

    with pytest.raises(ValueError):
        tokenize("病假", "maxmatch")
    with pytest.raises(ValueError):
        tokenize("病假", "keyword")


def test_an_unknown_tokenizer_strategy_raises() -> None:
    import pytest

    with pytest.raises(ValueError):
        tokenize("病假", "nonexistent")


def test_the_lexicon_is_built_from_the_corpus() -> None:
    from aiyykf.knowledge.corpus import load_corpus

    docs = load_corpus(corpus_dir())
    lex = build_lexicon(d.body for d in docs)
    assert len(lex) > 100
    assert all(2 <= len(w) <= 4 for w in lex)


def test_the_tokenizer_difference_is_measurable_not_a_feeling() -> None:
    """**中文分词策略的差异必须能量化** —— 不是「感觉更好」。"""
    from aiyykf.improvement.retrieval_tuner import RetrievalGridPoint

    grid = tuple(
        RetrievalGridPoint(
            f"E0-bm25/{tok}", replace(PROFILE_E0, tokenizer=tok), "tokenizer"
        )
        for tok in ("bigram", "unigram", "maxmatch", "keyword")
    )
    rows = run_retrieval_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=grid)
    recalls = {r.label: r.recall for r in rows}
    # 词典分词确实更差 —— 这是实测结论，必须钉住
    assert recalls["E0-bm25/bigram"] > recalls["E0-bm25/maxmatch"]
    assert recalls["E0-bm25/maxmatch"] > recalls["E0-bm25/keyword"]


# --- 融合 ---


def test_weighted_fusion_requires_a_known_normalizer() -> None:
    import pytest

    with pytest.raises(ValueError):
        weighted_fuse({"a": ["x"]}, {"a": {"x": 1.0}}, normalizer="unknown")


def _real_legs(question: str):
    """在**真实语料**上取一路 BM25 与一路 dense 的名次与分数。"""
    from aiyykf.knowledge.corpus import load_corpus
    from aiyykf.knowledge.embeddings import default_embedding_provider, cosine_similarity
    from aiyykf.knowledge.retrieval import BM25Index

    chunks = _chunks(load_corpus(corpus_dir()))
    index = BM25Index()
    for c in chunks:
        index.add(c.chunk_id, c.text)
    bm = index.search(question, k=len(chunks))
    prov = default_embedding_provider()
    vecs = prov.embed([c.text for c in chunks])
    qv = prov.embed([question])[0]
    dense = sorted(
        ((c.chunk_id, cosine_similarity(qv, v)) for c, v in zip(chunks, vecs)),
        key=lambda x: (-x[1], x[0]),
    )
    rankings = {
        "bm25": [h.doc_id for h in bm],
        "dense": [c for c, _ in dense],
    }
    scores = {
        "bm25": {h.doc_id: h.score for h in bm},
        "dense": {c: s for c, s in dense},
    }
    return rankings, scores


@pytest.mark.parametrize("question", [
    "退回的商品放哪里？",
    "病假连续两天需要什么材料",
    "差旅报销标准是什么",
])
@pytest.mark.parametrize("normalizer", ["minmax", "zscore", "none"])
def test_rrf_is_invariant_to_a_monotone_transform_but_weighted_fusion_is_not(
    question: str, normalizer: str
) -> None:
    """**这是本文件的核心断言 —— 「为什么工业界爱用 RRF」的可证明版本。**

    在**真实语料**上把两路分数做 log(1+x)（单调非线性变换）后：

    - RRF 的结果**完全不变**（它只用名次，不用分数）
    - 加权融合的 top-5 **会变**（归一化被分数分布的形状影响）

    **注意**：只用线性缩放（乘 10）测不出来 ——
    min-max 归一化对线性缩放本来就不变。
    **用线性缩放去测，会得到一个看起来正确、其实什么都没证明的结论。**
    """
    rankings, scores = _real_legs(question)
    chk = monotone_transform_check(rankings, scores, normalizer=normalizer)
    assert chk["rrf_same"] is True, (question, normalizer)
    assert chk["weighted_same"] is False, (question, normalizer)


def test_unnormalized_weighted_fusion_equals_pure_bm25() -> None:
    """**不归一化 = dense 腿被淹没 = 等于纯 BM25。**

    这是「必须归一化」最直接的证据：
    BM25 分数（≈8）比 cosine（≈0.35）大 20 倍，dense 腿的贡献直接没了。
    """
    rankings, scores = _real_legs("退回的商品放哪里？")
    out = weighted_fuse(rankings, scores, normalizer="none")
    assert out[:5] == rankings["bm25"][:5]

def test_the_normalizers_behave_as_documented() -> None:
    assert minmax_normalize({"a": 1.0, "b": 3.0}) == {"a": 0.0, "b": 1.0}
    z = zscore_normalize({"a": 1.0, "b": 3.0})
    assert z["a"] < 0 < z["b"]
    # 只有一个值时不能除零
    assert minmax_normalize({"a": 2.0}) == {"a": 1.0}


# --- 网格 ---


def test_the_grid_covers_every_parameter_family() -> None:
    grid = build_grid()
    families = {g.family for g in grid}
    assert {
        "baseline",
        "bm25-params",
        "tokenizer",
        "rrf-k",
        "fusion",
        "normalizer",
        "recall-depth",
        "rerank-top-n",
    } <= families
    assert len(grid) >= 25


def test_every_grid_row_is_reproducible() -> None:
    grid = build_grid()[:6]
    a = run_retrieval_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=grid)
    b = run_retrieval_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=grid)
    assert [r.as_dict() for r in a] == [r.as_dict() for r in b]


def test_the_worse_rows_are_not_dropped() -> None:
    """**表格里必须留着更差的行。**"""
    rows = run_retrieval_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=build_grid())
    assert len(rows) == len(build_grid())
    recalls = [r.recall for r in rows]
    assert min(recalls) < max(recalls)
    # keyword 分词那行是已知最差的 —— 必须还在
    kw = [r for r in rows if r.label.endswith("/keyword")]
    assert kw and kw[0].recall < max(recalls)


def test_the_parameter_fingerprint_uniquely_identifies_a_configuration() -> None:
    """**指纹的唯一职责是「追溯到具体配置」。**

    2026-11-08 修：原指纹漏了 `mode` 与 `fusion_weights`，
    后果是 `E0` 与 `E2-rrf/k=60` 指纹相同（**两套完全不同的检索栈**），
    4 个加权融合权重比指纹也全部相同 ——
    「加权融合的权重到底有没有用」这个问题，用旧指纹根本回答不了。
    """
    from aiyykf.knowledge.pipeline import RetrievalProfile

    grid = build_grid()
    fingerprints = [g.profile.param_fingerprint for g in grid]
    assert len(set(fingerprints)) == len(fingerprints), (
        "网格里有两行配置完全相同 —— 指纹必须能区分它们"
    )
    # 指纹必须真的包含模式与权重
    e0 = PROFILE_E0.param_fingerprint
    e2 = PROFILE_E2.param_fingerprint
    assert "mode=E0" in e0
    assert "mode=E2" in e2
    assert e0 != e2
    w = RetrievalProfile(
        mode="E2",
        embedding_profile="hash-v1",
        fusion="weighted",
        fusion_weights=(("bm25", 2.0), ("dense", 1.0)),
    ).param_fingerprint
    w11 = RetrievalProfile(
        mode="E2",
        embedding_profile="hash-v1",
        fusion="weighted",
        fusion_weights=(("bm25", 1.0), ("dense", 1.0)),
    ).param_fingerprint
    assert w != w11, "权重不同却算出同一个指纹 —— 指纹没起到区分作用"


def test_the_grid_has_no_duplicate_configurations() -> None:
    """**网格里的一行 == 一个可区分的配置。**

    原实现里 baseline / bm25-params / tokenizer / rrf-k 四处
    会产出同一个配置，报告里同一组数字出现两遍，
    看起来像「两个配置跑出同样结果」，其实是同一个配置打印了两次。
    """
    grid = build_grid()
    labels = [g.label for g in grid]
    assert len(set(labels)) == len(labels), "网格里有两行标签相同"


def test_each_row_carries_a_full_parameter_fingerprint() -> None:
    for g in build_grid():
        d = g.as_dict()
        for key in (
            "mode",
            "tokenizer",
            "bm25_k1",
            "bm25_b",
            "fusion",
            "rrf_k",
            "fusion_normalizer",
        ):
            assert key in d, key


def test_the_markdown_table_contains_every_row() -> None:
    rows = run_retrieval_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=build_grid()[:5])
    md = grid_to_markdown(rows)
    body = [ln for ln in md.splitlines() if ln.startswith("| `")]
    assert len(body) == len(rows)
