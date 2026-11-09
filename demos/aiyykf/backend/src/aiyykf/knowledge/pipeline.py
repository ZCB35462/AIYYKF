"""E0–E3 hybrid retrieval profiles (T10-real).

Modes
-----
- E0: BM25 only
- E1: dense cosine only (Qdrant if the caller passes an available store,
  else numpy-free Python cosine over embeddings)
- E2: RRF fusion of BM25 + dense rankings
- E3: E2 candidates reranked (default lexical overlap; API rerank pluggable)

Every result carries ``profile_id`` / ``mode`` / ``embedding_profile`` /
``rerank_profile``. Never report E0–E3 numbers without that profile id —
``hash-v1`` is explicitly not production embedding quality.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .embeddings import EmbeddingProvider, cosine_similarity, default_embedding_provider
from .rerank import LexicalOverlapReranker, RerankProvider
from .retrieval import BM25Index, rrf_scores
from .splitters import Chunk
from .vector import QdrantVectorStore

_VALID_MODES = ("E0", "E1", "E2", "E3")


@dataclass(frozen=True)
class RetrievalProfile:
    """Which E-mode to run, plus default labeling for the stack in use.

    **T53**：新增可扫参数（BM25 k1/b、中文分词策略、RRF k、融合方式与权重、
    召回深度、重排输出条数）。

    **E0–E3 四个常量保持原样** —— 默认值就是原来的行为，
    改了默认值等于改了基线，那是另一回事。
    """

    mode: str
    embedding_profile: str | None = None
    rerank_profile: str | None = None
    # --- T53 可扫参数（默认值 = 原行为） ---
    # BM25
    bm25_k1: float = 1.5
    bm25_b: float = 0.75
    # 中文分词策略：bigram | unigram | maxmatch | keyword
    tokenizer: str = "bigram"
    # RRF 的 k
    rrf_k: int = 60
    # 融合方式：rrf | weighted
    fusion: str = "rrf"
    # 加权融合的权重与归一化方式
    fusion_weights: tuple[tuple[str, float], ...] = ()
    fusion_normalizer: str = "minmax"
    # 召回深度（送进融合/重排的候选数）
    recall_depth: int = 0        # 0 = 不限（用全部）
    # 重排后取多少条
    rerank_top_n: int = 0        # 0 = 不限
    # T55: 词典类分词策略（maxmatch / keyword）需要词典 ——
    # **没有词典就报错，不静默降级**（降级了就测不出这个策略到底行不行）。
    lexicon: frozenset[str] | None = None

    def __post_init__(self) -> None:
        if self.mode not in _VALID_MODES:
            raise ValueError(f"unknown retrieval mode: {self.mode}")
        if self.fusion not in ("rrf", "weighted"):
            raise ValueError(f"unknown fusion: {self.fusion}")

    @property
    def profile_id(self) -> str:
        """**规范化标签 —— 不随参数变化。**

        这个字符串是**已有契约**（API 响应、评测报告、
        回归测试都依赖它）。把参数塞进来会让标签随调参漂移，
        存档的报告就再也对不上了。

        参数指纹走另一个属性 `param_fingerprint`。
        """
        return result_profile_id(self.mode, self.embedding_profile, self.rerank_profile)

    @property
    def param_fingerprint(self) -> str:
        """**参数指纹** —— 把可扫参数拼进一个字符串。

        用途：调参报告里每一行都要能追溯到具体配置。
        它**不进** `profile_id`，因为 profile_id 是规范化标签。

        **指纹必须能唯一确定配置**（2026-11-08 修）。
        原实现漏了 `mode` 与 `fusion_weights`，后果是：
        - `E0` 与 `E2-rrf/k=60` 指纹相同 —— 但它们是**两套完全不同的检索栈**；
        - 4 个加权融合权重比（1:1 / 2:1 / 1:2 / 3:1）指纹全部相同 ——
          **「加权融合权重有没有用」这个问题，用指纹根本回答不了**。

        **教训**：指纹的唯一职责是「追溯到具体配置」。
        少写一个字段，它就不再是指纹，只是标签。
        """
        weights = ",".join(
            f"{name}:{value:g}" for name, value in self.fusion_weights
        ) or "-"
        return (
            f"mode={self.mode}"
            f"#embed={self.embedding_profile or '-'}"
            f"#rerank={self.rerank_profile or '-'}"
            f"#tok={self.tokenizer}#k1={self.bm25_k1:g}#b={self.bm25_b:g}"
            f"#fusion={self.fusion}#rrfk={self.rrf_k}"
            f"#norm={self.fusion_normalizer}"
            f"#w={weights}"
            f"#depth={self.recall_depth}#topn={self.rerank_top_n}"
        )


PROFILE_E0 = RetrievalProfile(mode="E0")
PROFILE_E1 = RetrievalProfile(mode="E1", embedding_profile="hash-v1")
PROFILE_E2 = RetrievalProfile(mode="E2", embedding_profile="hash-v1")
PROFILE_E3 = RetrievalProfile(
    mode="E3", embedding_profile="hash-v1", rerank_profile="lex-overlap-v1"
)


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    doc_id: str
    text: str
    score: float
    score_kind: str  # bm25 | cosine | rrf | lex_overlap
    mode: str
    profile_id: str
    embedding_profile: str | None
    rerank_profile: str | None
    # T55: 引用要带标题路径 —— 读者一眼看出「引的是哪一章哪一条」。
    heading_path: tuple[str, ...] = ()


def result_profile_id(
    mode: str, embedding_profile: str | None, rerank_profile: str | None
) -> str:
    """Canonical profile label recorded on every retrieved chunk."""
    if mode == "E0":
        return "E0-bm25"
    emb = embedding_profile or "unspecified"
    if mode == "E1":
        return f"E1-dense/{emb}"
    if mode == "E2":
        return f"E2-rrf/{emb}"
    if mode == "E3":
        return f"E3-rrf-rerank/{emb}/{rerank_profile or 'lex-overlap-v1'}"
    raise ValueError(f"unknown retrieval mode: {mode}")


def hybrid_retrieve(
    query: str,
    chunks: Sequence[Chunk],
    profile: RetrievalProfile,
    *,
    k: int = 5,
    embedding_provider: EmbeddingProvider | None = None,
    reranker: RerankProvider | None = None,
    vector_store: QdrantVectorStore | None = None,
) -> list[RetrievedChunk]:
    """Retrieve chunks under the profile's E-mode with real scores only.

    K03：profile 是检索参数的**唯一权威** —— rrf_k 以前还有第二个来源
    （本函数的 rrf_k kwarg，默认 60），把 profile.rrf_k 盖掉：调参扫描的
    rrf_k 根本没生效，和 T55 修的 k1/b 丢失是同一个病。双源已收敛：
    要改 rrf_k 就改 profile（发布配置经 core/retrieval_settings 解析进来）。
    """
    if k <= 0:
        raise ValueError("k must be positive")
    pool = list(chunks)
    if not pool:
        return []
    mode = profile.mode
    if mode == "E0":
        # T55 修：**E0 之前把 profile 里的 k1 / b / tokenizer 全丢了** ——
        # 每次都用默认值。后果是「参数扫描」扫的其实是同一个配置，
        # 结论必然是「参数之间没差别」。
        # **这是个会骗人的 bug**：它让调参看起来像做了，其实没生效。
        return _hits_from_pairs(
            pool,
            _bm25_ranked(
                query,
                pool,
                k1=profile.bm25_k1,
                b=profile.bm25_b,
                tokenizer=profile.tokenizer,
                lexicon=profile.lexicon,
            )[:k],
            "bm25",
            "E0",
            None,
            None,
            None,
        )
    provider = embedding_provider or default_embedding_provider()
    if mode == "E1":
        pairs = _dense_ranked(query, pool, provider, vector_store=vector_store)[:k]
        return _hits_from_pairs(
            pool,
            pairs,
            "cosine",
            "E1",
            provider.profile_id,
            None,
            result_profile_id("E1", provider.profile_id, None),
        )
    if mode not in ("E2", "E3"):
        raise ValueError(f"unknown retrieval mode: {mode}")

    bm25_pairs = _bm25_ranked(
        query,
        pool,
        k1=profile.bm25_k1,
        b=profile.bm25_b,
        tokenizer=profile.tokenizer,
        lexicon=profile.lexicon,
    )
    dense_pairs = _dense_ranked(query, pool, provider, vector_store=vector_store)
    depth = profile.recall_depth if profile.recall_depth > 0 else len(pool)
    rankings = {
        "bm25": [cid for cid, _ in bm25_pairs][:depth],
        "dense": [cid for cid, _ in dense_pairs][:depth],
    }
    raw_scores = {
        "bm25": {cid: float(s) for cid, s in bm25_pairs},
        "dense": {cid: float(s) for cid, s in dense_pairs},
    }
    if profile.fusion == "weighted":
        from .fusion import weighted_fuse

        weights = dict(profile.fusion_weights) or None
        fused_ids = weighted_fuse(
            rankings,
            raw_scores,
            weights=weights,
            normalizer=profile.fusion_normalizer,
            k=profile.rrf_k,
        )
        scores = {cid: 0.0 for cid in fused_ids}
    else:
        scores = rrf_scores(rankings, k=profile.rrf_k)
        fused_ids = [
            d for d, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        ]
    # QA 回归（D3）：单腿断层第一的块被另一腿稀释 → 各腿前 2 名保底进池
    from ..knowledge.retrieval import rescue_leg_tops

    fused_ids = rescue_leg_tops(fused_ids, rankings, k=k, per_leg=2)
    if mode == "E2":
        return _hits_from_pairs(
            pool,
            [(cid, scores[cid]) for cid in fused_ids[:k]],
            "rrf",
            "E2",
            provider.profile_id,
            None,
            result_profile_id("E2", provider.profile_id, None),
        )

    rr = reranker or LexicalOverlapReranker()
    by_id = {c.chunk_id: c for c in pool}
    reranked = rr.rerank(query, [(cid, by_id[cid].text) for cid in fused_ids])
    top_n = profile.rerank_top_n if profile.rerank_top_n > 0 else len(reranked)
    return _hits_from_pairs(
        pool,
        reranked[:top_n],
        "lex_overlap",
        "E3",
        provider.profile_id,
        rr.profile_id,
        result_profile_id("E3", provider.profile_id, rr.profile_id),
    )


def _hits_from_pairs(
    pool: Sequence[Chunk],
    pairs: Sequence[tuple[str, float]],
    score_kind: str,
    mode: str,
    embedding_profile: str | None,
    rerank_profile: str | None,
    profile_id: str | None,
) -> list[RetrievedChunk]:
    by_id = {c.chunk_id: c for c in pool}
    label = profile_id or result_profile_id(mode, embedding_profile, rerank_profile)
    out: list[RetrievedChunk] = []
    for cid, score in pairs:
        c = by_id[cid]
        out.append(
            RetrievedChunk(
                chunk_id=cid,
                doc_id=c.doc_id,
                text=c.text,
                score=score,
                score_kind=score_kind,
                mode=mode,
                profile_id=label,
                embedding_profile=embedding_profile,
                rerank_profile=rerank_profile,
                heading_path=tuple(c.heading_path),
            )
        )
    return out


def _bm25_ranked(
    query: str,
    pool: Sequence[Chunk],
    *,
    k1: float = 1.5,
    b: float = 0.75,
    tokenizer: str = "bigram",
    lexicon: frozenset[str] | None = None,
) -> list[tuple[str, float]]:
    """BM25 排序。**k1 / b / tokenizer / lexicon 可注入** —— T53/T55 用它们做参数扫描。"""
    index = BM25Index(k1=k1, b=b, tokenizer=tokenizer, lexicon=lexicon)
    for c in pool:
        index.add(c.chunk_id, c.text)
    return [(h.doc_id, h.score) for h in index.search(query, k=len(pool))]




# ---------------------------------------------------------------------------
# M2 O03：纯检索诊断 —— 授权候选 + 排名/过滤 + 版本指纹；不发模型请求
# ---------------------------------------------------------------------------


def diagnose_retrieval(
    question: str,
    ctx: Any,
    profile: RetrievalProfile,
    *,
    chunks: Sequence[Any],
    k: int = 5,
    embedding_provider: Any = None,
    reranker: Any = None,
    vector_store: Any = None,
    allowed_doc_ids: Sequence[str] | None = None,
    doc_versions: Mapping[str, str] | None = None,
    applicable_versions: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """纯检索诊断（与「生成试答」分开）：**不发任何模型请求**。

    返回授权候选（带排名/评分/指纹）、被过滤的命中（带原因）与版本指纹。
    授权/版本过滤在这里如实记因 —— 过滤不是「没检索到」，两者的修法不同。
    """
    hits = hybrid_retrieve(
        question,
        chunks,
        profile,
        k=k,
        embedding_provider=embedding_provider,
        reranker=reranker,
        vector_store=vector_store,
    )
    allowed = {str(d) for d in (allowed_doc_ids or ())}
    versions = dict(doc_versions or {})
    required_versions = dict(applicable_versions or {})

    candidates: list[dict[str, Any]] = []
    filtered: list[dict[str, Any]] = []
    for rank, hit in enumerate(hits, start=1):
        entry = {
            "rank": rank,
            "chunk_id": hit.chunk_id,
            "doc_id": hit.doc_id,
            "score": round(float(hit.score), 6),
            "score_kind": hit.score_kind,
            "profile_id": hit.profile_id,
            "heading_path": list(hit.heading_path),
        }
        if allowed_doc_ids is not None and hit.doc_id not in allowed:
            filtered.append({**entry, "reason": "无权（不在当前授权文档范围）"})
            continue
        want = required_versions.get(hit.doc_id)
        have = versions.get(hit.doc_id)
        if want is not None and have is not None and str(have) != str(want):
            filtered.append(
                {
                    **entry,
                    "reason": f"版本不适用（文档版本 {have} ≠ 作答时点适用版本 {want}）",
                }
            )
            continue
        candidates.append(entry)

    fingerprints = {
        doc_id: str(versions.get(doc_id, ""))
        for doc_id in sorted({c["doc_id"] for c in candidates})
    }
    return {
        "question": question,
        "profile": {
            "id": result_profile_id(profile.mode, profile.embedding_profile, profile.rerank_profile),
            "fingerprint": profile.param_fingerprint,
        },
        "candidates": candidates,
        "filtered": filtered,
        "version_fingerprints": fingerprints,
        "model_called": False,
    }



def _dense_ranked(
    query: str,
    pool: Sequence[Chunk],
    provider: EmbeddingProvider,
    *,
    vector_store: QdrantVectorStore | None = None,
) -> list[tuple[str, float]]:
    vectors = provider.embed([c.text for c in pool])
    qvec = provider.embed([query])[0]
    if vector_store is not None and vector_store.available():
        vector_store.ensure_collection(dim=len(qvec))
        # **全量替换而不是只 upsert** ——
        # 只 upsert 会把旧切片的点留在库里（实测踩过：策略切换后块数 33→52，
        # Qdrant 里还留着 33 个旧点），dense 腿会拿过期向量参与排序。
        # T54 的索引体检就是来挡这种脏索引的。
        if hasattr(vector_store, "replace_all"):
            vector_store.replace_all(
                [(c.chunk_id, vec, {"doc_id": c.doc_id}) for c, vec in zip(pool, vectors)]
            )
        else:
            vector_store.upsert(
                [(c.chunk_id, vec, {"doc_id": c.doc_id}) for c, vec in zip(pool, vectors)]
            )
        raw = vector_store.search(qvec, k=len(pool))
        return [(cid, float(score)) for cid, score, _meta in raw]
    scored = [
        (c.chunk_id, cosine_similarity(qvec, vec)) for c, vec in zip(pool, vectors)
    ]
    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored
