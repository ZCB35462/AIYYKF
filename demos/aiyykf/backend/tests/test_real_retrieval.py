"""T10-real: embedding profiles + rerank + E0–E3 hybrid retrieval.

Scores must be real (BM25 / cosine / RRF / lexical coverage). Profile ids are
recorded on every hit so E0–E3 results are never claimed without their profile.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import pytest

from aiyykf.knowledge.corpus import load_corpus
from aiyykf.knowledge.embeddings import (
    HashEmbeddingProvider,
    OpenAICompatibleEmbeddingProvider,
    cosine_similarity,
    default_embedding_provider,
)
from aiyykf.knowledge.pipeline import (
    PROFILE_E0,
    PROFILE_E1,
    PROFILE_E2,
    PROFILE_E3,
    RetrievalProfile,
    hybrid_retrieve,
)
from aiyykf.knowledge.rerank import LexicalOverlapReranker
from aiyykf.knowledge.retrieval import BM25Index
from aiyykf.knowledge.splitters import Chunk, chunk_document

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"


class MapEmbeddingProvider:
    """Test-only embedder with fixed vectors; pipeline cosine stays real."""

    profile_id = "map-test"
    production_quality = False

    def __init__(self, mapping: dict[str, list[float]]) -> None:
        self.mapping = mapping

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [list(self.mapping[t]) for t in texts]


def _leave_chunks(max_chars: int = 180) -> list[Chunk]:
    docs = load_corpus(CORPUS_DIR)
    out: list[Chunk] = []
    for d in docs:
        out.extend(chunk_document(d, max_chars=max_chars))
    return out


def test_hash_v1_is_deterministic_and_not_production_quality() -> None:
    p = HashEmbeddingProvider()
    assert p.profile_id == "hash-v1"
    assert p.production_quality is False
    a = p.embed(["请假申请材料", "请假申请材料"])[0]
    b = p.embed(["请假申请材料"])[0]
    assert a == b
    other = p.embed(["盘点差异调整单"])[0]
    assert other != a
    norm = sum(x * x for x in a) ** 0.5
    assert 0.99 <= norm <= 1.01


def test_default_embedding_provider_falls_back_to_hash_v1(monkeypatch) -> None:
    for key in (
        "AIYYKF_EMBEDDING_PROVIDER",
        "AIYYKF_EMBEDDING_BASE_URL",
        "AIYYKF_EMBEDDING_API_KEY",
        "AIYYKF_EMBEDDING_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    p = default_embedding_provider()
    assert p.profile_id == "hash-v1"
    assert p.production_quality is False


def test_openai_compatible_provider_plugs_in_via_env(monkeypatch) -> None:
    monkeypatch.setenv("AIYYKF_EMBEDDING_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("AIYYKF_EMBEDDING_API_KEY", "test-key")
    monkeypatch.setenv("AIYYKF_EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.delenv("AIYYKF_EMBEDDING_PROVIDER", raising=False)
    p = default_embedding_provider()
    assert isinstance(p, OpenAICompatibleEmbeddingProvider)
    assert p.profile_id == "openai-compatible/text-embedding-3-small"
    assert p.production_quality is True


def test_e0_bm25_finds_leave_text() -> None:
    chunks = _leave_chunks()
    hits = hybrid_retrieve("病假证明材料", chunks, PROFILE_E0, k=5)
    assert hits
    assert all(h.mode == "E0" for h in hits)
    assert all(h.score_kind == "bm25" for h in hits)
    assert all(h.profile_id == "E0-bm25" for h in hits)
    top = hits[:3]
    assert any(h.doc_id == "POL-LEAVE-002" for h in top)
    joined = "".join(h.text for h in top)
    assert "病假" in joined or "请假" in joined


def test_e0_scores_match_bm25_not_placeholders() -> None:
    docs = [d for d in load_corpus(CORPUS_DIR) if d.category == "leave"]
    chunks = chunk_document(docs[0], max_chars=180)
    query = "病假证明材料"
    hits = hybrid_retrieve(query, chunks, PROFILE_E0, k=5)
    index = BM25Index()
    for c in chunks:
        index.add(c.chunk_id, c.text)
    expected = {h.doc_id: h.score for h in index.search(query, k=len(chunks))}
    assert len(hits) >= 2
    for h in hits:
        assert h.score == pytest.approx(expected[h.chunk_id])
        assert h.score > 0
    assert len({round(h.score, 6) for h in hits}) > 1


def test_e1_dense_scores_are_real_cosine() -> None:
    chunks = [
        Chunk(chunk_id="A", doc_id="dA", text="请假申请 请假申请 请假申请", start=0, end=12, ordinal=0),
        Chunk(chunk_id="B", doc_id="dB", text="报销发票行程单", start=0, end=7, ordinal=0),
        Chunk(chunk_id="C", doc_id="dC", text="盘点差异调整单", start=0, end=7, ordinal=0),
    ]
    provider = HashEmbeddingProvider()
    query = "请假申请"
    hits = hybrid_retrieve(query, chunks, PROFILE_E1, k=3, embedding_provider=provider)
    assert hits[0].chunk_id == "A"
    qv = provider.embed([query])[0]
    for h in hits:
        cv = provider.embed([h.text])[0]
        assert h.score == pytest.approx(cosine_similarity(qv, cv))
        assert h.score_kind == "cosine"
        assert h.embedding_profile == "hash-v1"


def test_e2_rrf_fuses_bm25_and_dense_rankings() -> None:
    query = "请假申请"
    chunks = [
        Chunk(chunk_id="A", doc_id="dA", text="请假申请 请假申请 请假申请", start=0, end=12, ordinal=0),
        Chunk(chunk_id="B", doc_id="dB", text="相关流程说明", start=0, end=6, ordinal=0),
        Chunk(chunk_id="C", doc_id="dC", text="报销发票行程单", start=0, end=7, ordinal=0),
    ]
    embedder = MapEmbeddingProvider(
        {
            "请假申请 请假申请 请假申请": [1.0, 0.0, 0.0],
            "相关流程说明": [0.0, 1.0, 0.0],
            "报销发票行程单": [0.0, 0.0, 1.0],
            "请假申请": [0.0, 0.9, 0.1],
        }
    )
    bm25_hits = hybrid_retrieve(query, chunks, PROFILE_E0, k=3)
    dense_hits = hybrid_retrieve(query, chunks, PROFILE_E1, k=3, embedding_provider=embedder)
    assert bm25_hits[0].chunk_id == "A"
    assert dense_hits[0].chunk_id == "B"

    fused = hybrid_retrieve(query, chunks, PROFILE_E2, k=3, embedding_provider=embedder)
    ids = [h.chunk_id for h in fused]
    assert set(ids) >= {"A", "B"}
    assert all(h.score_kind == "rrf" for h in fused)
    assert all(h.score > 0 for h in fused)

    bm25_rank = {h.chunk_id: i + 1 for i, h in enumerate(bm25_hits)}
    dense_rank = {h.chunk_id: i + 1 for i, h in enumerate(dense_hits)}
    for h in fused:
        expected = 0.0
        if h.chunk_id in bm25_rank:
            expected += 1.0 / (60 + bm25_rank[h.chunk_id])
        if h.chunk_id in dense_rank:
            expected += 1.0 / (60 + dense_rank[h.chunk_id])
        assert h.score == pytest.approx(expected)


def test_e3_reorders_by_lexical_overlap() -> None:
    query = "请假申请材料"
    chunks = [
        Chunk(chunk_id="A", doc_id="dA", text="请假申请 请假申请 请假申请", start=0, end=12, ordinal=0),
        Chunk(chunk_id="B", doc_id="dB", text="请假申请需要提交材料后归档", start=0, end=12, ordinal=0),
        Chunk(chunk_id="C", doc_id="dC", text="报销发票行程单", start=0, end=7, ordinal=0),
    ]
    embedder = MapEmbeddingProvider(
        {
            "请假申请 请假申请 请假申请": [1.0, 0.0, 0.0],
            "请假申请需要提交材料后归档": [0.1, 0.9, 0.0],
            "报销发票行程单": [0.0, 0.0, 1.0],
            "请假申请材料": [1.0, 0.0, 0.0],
        }
    )
    e2 = hybrid_retrieve(query, chunks, PROFILE_E2, k=3, embedding_provider=embedder)
    e3 = hybrid_retrieve(query, chunks, PROFILE_E3, k=3, embedding_provider=embedder)
    assert e2[0].chunk_id == "A"
    assert e3[0].chunk_id == "B"
    assert e3[0].score_kind == "lex_overlap"
    assert e3[0].score > e3[1].score
    assert {h.chunk_id for h in e3} == {"A", "B", "C"}
    assert all(h.mode == "E3" for h in e3)
    assert all(h.rerank_profile == "lex-overlap-v1" for h in e3)


def test_lexical_overlap_reranker_reorders() -> None:
    r = LexicalOverlapReranker()
    assert r.profile_id == "lex-overlap-v1"
    ranked = r.rerank(
        "请假申请材料",
        [
            ("A", "请假申请 请假申请"),
            ("B", "请假申请需要提交材料"),
        ],
    )
    assert [cid for cid, _ in ranked] == ["B", "A"]
    assert ranked[0][1] > ranked[1][1]


def test_results_carry_profile_labels() -> None:
    query = "请假申请材料"
    chunks = [
        Chunk(chunk_id="A", doc_id="dA", text="请假申请需要提交材料", start=0, end=10, ordinal=0),
        Chunk(chunk_id="B", doc_id="dB", text="报销发票行程单", start=0, end=7, ordinal=0),
    ]
    embedder = MapEmbeddingProvider(
        {
            "请假申请需要提交材料": [1.0, 0.0],
            "报销发票行程单": [0.0, 1.0],
            "请假申请材料": [1.0, 0.0],
        }
    )
    cases = [
        (PROFILE_E0, "E0", None, None, "E0-bm25"),
        (PROFILE_E1, "E1", "map-test", None, "E1-dense/map-test"),
        (PROFILE_E2, "E2", "map-test", None, "E2-rrf/map-test"),
        (PROFILE_E3, "E3", "map-test", "lex-overlap-v1", "E3-rrf-rerank/map-test/lex-overlap-v1"),
    ]
    for profile, mode, embed_label, rerank_label, profile_id in cases:
        hits = hybrid_retrieve(query, chunks, profile, k=2, embedding_provider=embedder)
        assert hits
        for h in hits:
            assert h.mode == mode
            assert h.embedding_profile == embed_label
            assert h.rerank_profile == rerank_label
            assert h.profile_id == profile_id


def test_default_profiles_record_hash_v1_label() -> None:
    assert PROFILE_E0.profile_id == "E0-bm25"
    assert "hash-v1" in PROFILE_E1.profile_id
    assert "hash-v1" in PROFILE_E2.profile_id
    p3 = RetrievalProfile(mode="E3", embedding_profile="hash-v1", rerank_profile="lex-overlap-v1")
    assert "hash-v1" in p3.profile_id
    assert "lex-overlap-v1" in p3.profile_id
