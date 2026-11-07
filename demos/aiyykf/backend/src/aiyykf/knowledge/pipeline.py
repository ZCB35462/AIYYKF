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
from typing import Sequence

from .embeddings import EmbeddingProvider, cosine_similarity, default_embedding_provider
from .rerank import LexicalOverlapReranker, RerankProvider
from .retrieval import BM25Index, rrf_scores
from .splitters import Chunk
from .vector import QdrantVectorStore

_VALID_MODES = ("E0", "E1", "E2", "E3")


@dataclass(frozen=True)
class RetrievalProfile:
    """Which E-mode to run, plus default labeling for the stack in use."""

    mode: str
    embedding_profile: str | None = None
    rerank_profile: str | None = None

    def __post_init__(self) -> None:
        if self.mode not in _VALID_MODES:
            raise ValueError(f"unknown retrieval mode: {self.mode}")

    @property
    def profile_id(self) -> str:
        return result_profile_id(self.mode, self.embedding_profile, self.rerank_profile)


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
    rrf_k: int = 60,
) -> list[RetrievedChunk]:
    """Retrieve chunks under the profile's E-mode with real scores only."""
    if k <= 0:
        raise ValueError("k must be positive")
    pool = list(chunks)
    if not pool:
        return []
    mode = profile.mode
    if mode == "E0":
        return _hits_from_pairs(pool, _bm25_ranked(query, pool)[:k], "bm25", "E0", None, None, None)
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

    rankings = {
        "bm25": [cid for cid, _ in _bm25_ranked(query, pool)],
        "dense": [cid for cid, _ in _dense_ranked(query, pool, provider, vector_store=vector_store)],
    }
    scores = rrf_scores(rankings, k=rrf_k)
    fused_ids = [d for d, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))]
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
    return _hits_from_pairs(
        pool,
        reranked[:k],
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
            )
        )
    return out


def _bm25_ranked(query: str, pool: Sequence[Chunk]) -> list[tuple[str, float]]:
    index = BM25Index()
    for c in pool:
        index.add(c.chunk_id, c.text)
    return [(h.doc_id, h.score) for h in index.search(query, k=len(pool))]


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
