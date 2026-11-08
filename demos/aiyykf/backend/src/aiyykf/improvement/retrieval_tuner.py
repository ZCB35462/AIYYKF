"""T53: 召回与排序调优 —— 参数扫描 runner。

**扫什么**

| 层 | 参数 | 候选值 | 调它的理由 |
|---|---|---|---|
| BM25 | k1 / b | k1 ∈ {1.2, 1.5, 2.0}, b ∈ {0.5, 0.75, 1.0} | b 控制文档长度归一化 |
| 分词 | 中文分词方式 | bigram / unigram / maxmatch / keyword | **中文 BM25 的第一影响因素** |
| RRF | k | {10, 30, 60, 100} | k 越小越强调头部排名差异 |
| 融合 | 权重比 | {1:1, 2:1, 1:2, 3:1} | 权重型融合 vs RRF 排名型融合 |
| 召回 | top_k | {5, 10, 20, 50} | 召回深度 ↑ 但排序质量可能 ↓ |
| 重排 | top_n | {3, 5, 10} | 重排后取多少进生成 |

**必须包含的实验**：RRF vs 加权融合。
加权融合要先把两路分数归一化，而 BM25 分数无上界、cosine 有界 ——
归一化方式会影响结果。RRF 用排名规避了这个问题。
**这个对比能讲出「为什么工业界爱用 RRF」的原理性理解**，
而不是只说「业界都用 RRF」。

"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Sequence

from ..knowledge.chunking_config import load_chunking_config
from ..knowledge.corpus import load_corpus
from ..knowledge.pipeline import PROFILE_E0, RetrievalProfile, hybrid_retrieve
from ..knowledge.retrieval import build_lexicon
from ..knowledge.splitters import chunk_by_strategy
from .retrieval_metrics import RankedChunk, RetrievalCase, aggregate, score_case


@dataclass(frozen=True)
class RetrievalGridPoint:
    """检索栈的一个配置点。"""

    label: str
    profile: RetrievalProfile
    family: str = ""

    def as_dict(self) -> dict[str, Any]:
        p = self.profile
        return {
            "label": self.label,
            "family": self.family,
            "mode": p.mode,
            "tokenizer": p.tokenizer,
            "bm25_k1": p.bm25_k1,
            "bm25_b": p.bm25_b,
            "fusion": p.fusion,
            "rrf_k": p.rrf_k,
            "fusion_normalizer": p.fusion_normalizer,
            "fusion_weights": [list(w) for w in p.fusion_weights],
            "recall_depth": p.recall_depth,
            "rerank_top_n": p.rerank_top_n,
            "param_fingerprint": p.param_fingerprint,
        }


@dataclass(frozen=True)
class RetrievalRow:
    """一行的实测结果。

    **T17 修**：`k` 是**实跑的 top-k**，不是写死的 5。

    原实现把指标键名写成 `"recall@5"` 而 `k` 是入参 ——
    于是 k=3 跑出来的数字被标成 @5，报告读起来比实际更好。
    这正是计划 05 点名的「rank 融合 k 与 top-k 不能混称同一个参数」
    的同一条纪律：**键名里的数字必须是真跑的那个数字。**
    """

    label: str
    family: str
    hit_rate: float
    recall: float
    mrr: float
    ndcg: float
    fragmentation: float
    cases: int
    profile_id: str
    k: int = 5
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "family": self.family,
            "profile_id": self.profile_id,
            "top_k": self.k,
            f"hit_rate@{self.k}": round(self.hit_rate, 4),
            f"recall@{self.k}": round(self.recall, 4),
            f"mrr@{self.k}": round(self.mrr, 4),
            f"ndcg@{self.k}": round(self.ndcg, 4),
            "chunk_fragmentation_rate": round(self.fragmentation, 4),
            "cases": self.cases,
            **self.details,
        }


def build_grid() -> tuple[RetrievalGridPoint, ...]:
    """构造完整的扫描网格。**每一行都保留，包括更差的行。**"""
    grid: list[RetrievalGridPoint] = []
    # --- 基线 ---
    grid.append(
        RetrievalGridPoint("E0-bm25/bigram/k1=1.5/b=0.75", PROFILE_E0, "baseline")
    )
    # --- BM25 k1 / b ---
    for k1 in (1.2, 1.5, 2.0):
        for b in (0.5, 0.75, 1.0):
            p = replace(PROFILE_E0, bm25_k1=k1, bm25_b=b)
            grid.append(
                RetrievalGridPoint(
                    f"E0-bm25/bigram/k1={k1}/b={b}", p, "bm25-params"
                )
            )
    # --- 中文分词策略 ---
    for tok in ("bigram", "unigram", "maxmatch", "keyword"):
        p = replace(PROFILE_E0, tokenizer=tok)
        grid.append(
            RetrievalGridPoint(f"E0-bm25/{tok}", p, "tokenizer")
        )
    # --- RRF k ---
    for rk in (10, 30, 60, 100):
        p = replace(PROFILE_E0, mode="E2", embedding_profile="hash-v1", rrf_k=rk)
        grid.append(RetrievalGridPoint(f"E2-rrf/rrf_k={rk}", p, "rrf-k"))
    # --- 融合方式与权重 ---
    for w_bm25, w_dense in ((1.0, 1.0), (2.0, 1.0), (1.0, 2.0), (3.0, 1.0)):
        p = replace(
            PROFILE_E0,
            mode="E2",
            embedding_profile="hash-v1",
            fusion="weighted",
            fusion_weights=(("bm25", w_bm25), ("dense", w_dense)),
            fusion_normalizer="minmax",
        )
        grid.append(
            RetrievalGridPoint(
                f"E2-weighted/minmax/bm25:{w_bm25:g}/dense:{w_dense:g}", p, "fusion"
            )
        )
    # 归一化方式对比
    for norm in ("minmax", "zscore", "none"):
        p = replace(
            PROFILE_E0,
            mode="E2",
            embedding_profile="hash-v1",
            fusion="weighted",
            fusion_weights=(("bm25", 1.0), ("dense", 1.0)),
            fusion_normalizer=norm,
        )
        grid.append(
            RetrievalGridPoint(f"E2-weighted/{norm}/1:1", p, "normalizer")
        )
    # --- 召回深度 ---
    for depth in (5, 10, 20, 50):
        p = replace(PROFILE_E0, mode="E2", embedding_profile="hash-v1", recall_depth=depth)
        grid.append(RetrievalGridPoint(f"E2-rrf/depth={depth}", p, "recall-depth"))
    # --- 重排输出条数 ---
    for n in (3, 5, 10):
        p = replace(
            PROFILE_E0,
            mode="E3",
            embedding_profile="hash-v1",
            rerank_profile="lex-overlap-v1",
            rerank_top_n=n,
        )
        grid.append(RetrievalGridPoint(f"E3-rerank/top_n={n}", p, "rerank-top-n"))
    # --- 去重（2026-11-08 修）---
    #
    # 构造网格时有三种情形会产出**完全相同**的配置：
    # 1. baseline 行 与 bm25-params 里的 k1=1.5/b=0.75 行；
    # 2. tokenizer 里的 "bigram" 行 与上面那一行；
    # 3. rrf-k 里的 k=60 行（E2 + rrf_k=60）。
    #
    # 留着重复行**不是**「更完整」—— 它会让同一组数字在报告里出现两遍，
    # 让人以为「有两个配置跑出同样结果」，其实是同一个配置被打印了两次。
    # **网格里的一行 == 一个可区分的配置。**
    seen = set()
    unique = []
    for pt in grid:
        fp = pt.profile.param_fingerprint
        if fp in seen:
            continue
        seen.add(fp)
        unique.append(pt)
    return tuple(unique)


def _lexicon(docs):
    """从语料长词典（供 maxmatch / keyword 策略用）。"""
    return build_lexicon(d.body for d in docs)


def _chunks(docs):
    """用默认切片策略切块 —— T51 的结论。"""
    cfg = load_chunking_config()
    out = []
    for doc in docs:
        out.extend(chunk_by_strategy(doc, cfg.default))
    return out


class _Fake:
    """轻量 hit 载体 —— 词典策略只需要 chunk_id/doc_id/text/score。"""

    __slots__ = ("chunk_id", "doc_id", "text", "score")

    def __init__(self, chunk_id, doc_id, text, score):
        self.chunk_id = chunk_id
        self.doc_id = doc_id
        self.text = text
        self.score = score


def _retrieve(profile, question, chunks, lexicon, needs_lex, k):
    """跑一次检索。**词典策略在这里注入词典** ——
    profile 本身是 frozen 的，不该被临时改。
    """
    if not needs_lex:
        return hybrid_retrieve(question, chunks, profile, k=k)
    from ..knowledge.retrieval import BM25Index

    index = BM25Index(
        k1=profile.bm25_k1, b=profile.bm25_b,
        tokenizer=profile.tokenizer, lexicon=lexicon,
    )
    for c in chunks:
        index.add(c.chunk_id, c.text)
    by_id = {c.chunk_id: c for c in chunks}
    hits = index.search(question, k=k)
    return [
        _Fake(h.doc_id, by_id[h.doc_id].doc_id, by_id[h.doc_id].text, h.score)
        for h in hits
    ]


def run_retrieval_grid(
    *,
    cases,
    corpus_dir,
    grid=None,
    k=5,
    lexicon=None,
):
    """跑完整张检索网格。**返回全部行 —— 包括更差的行。**"""
    pts = tuple(grid) if grid is not None else build_grid()
    docs = load_corpus(corpus_dir)
    chunks = _chunks(docs)
    lex = lexicon if lexicon is not None else _lexicon(docs)
    pool = [
        RankedChunk(chunk_id=c.chunk_id, doc_id=c.doc_id, text=c.text, rank=0)
        for c in chunks
    ]
    rows = []
    for pt in pts:
        needs_lex = pt.profile.tokenizer in ("maxmatch", "keyword")
        scores = []
        for case in cases:
            if case.expect_reject:
                continue
            hits = _retrieve(pt.profile, case.question, chunks, lex, needs_lex, k)
            ranked = [
                RankedChunk(
                    chunk_id=h.chunk_id,
                    doc_id=h.doc_id,
                    text=h.text,
                    rank=i + 1,
                )
                for i, h in enumerate(hits)
            ]
            scores.append(score_case(case, ranked, k=k, all_chunks=pool))
        agg = aggregate(scores)
        rows.append(
            RetrievalRow(
                label=pt.label,
                family=pt.family,
                hit_rate=float(agg["hit_rate@k"]),
                recall=float(agg["recall@k"]),
                mrr=float(agg["mrr@k"]),
                ndcg=float(agg["ndcg@k"]),
                fragmentation=float(agg["chunk_fragmentation_rate"]),
                cases=len(scores),
                profile_id=pt.profile.profile_id,
                k=k,
                details={
                    "param_fingerprint": pt.profile.param_fingerprint,
                    # **rrf_k 与 top_k 分开记** —— 两个不同的参数。
                    "rrf_k": pt.profile.rrf_k,
                },
            )
        )
    return rows


def grid_to_markdown(rows, k=5):
    """出 Markdown 对比表。**全部行都保留。**"""
    lines = []
    lines.append("| 配置 | 家族 | Recall@%d | MRR@%d | nDCG@%d |" % (k, k, k))
    lines.append("|---|---|---|---|---|")
    for r in rows:
        lines.append(
            "| `%s` | %s | %.4f | %.4f | %.4f |"
            % (r.label, r.family, r.recall, r.mrr, r.ndcg)
        )
    return "\n".join(lines)
