"""T10 corpus chunking + hybrid retrieval (BM25 + optional Qdrant)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from aiyykf.knowledge.corpus import load_corpus
from aiyykf.knowledge.splitters import chunk_document
from aiyykf.knowledge.retrieval import BM25Index, rrf_fuse


def test_chunk_covers_text_with_offsets() -> None:
    corpus_dir = (
        Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"
    )
    docs = load_corpus(corpus_dir)
    assert docs
    target = next((d for d in docs if d.category == "leave"), docs[0])
    chunks = chunk_document(target, max_chars=200)
    assert chunks
    assert all(c.doc_id == target.doc_id for c in chunks)
    body = target.body
    for c in chunks:
        assert body[c.start : c.end] == c.text
        assert c.text.strip()


def test_bm25_retrieves_matching_chunk() -> None:
    texts = [
        "请假需要提前提交申请表",
        "报销需要发票和行程单",
        "盘点差异要填写调整单",
    ]
    index = BM25Index()
    for i, t in enumerate(texts):
        index.add(f"c{i}", t)
    hits = index.search("请假申请", k=1)
    assert hits and hits[0].doc_id == "c0"


def test_rrf_fuses_rankings() -> None:
    a = ["c1", "c2", "c3"]
    b = ["c2", "c1", "c4"]
    fused = rrf_fuse({"bm25": a, "dense": b}, k=60)
    assert fused[0] in ("c1", "c2")
    assert set(fused) >= {"c1", "c2"}


def test_qdrant_optional_roundtrip() -> None:
    """If Qdrant is up, index+search; else skip (not a fake pass)."""
    from aiyykf.knowledge.vector import QdrantVectorStore

    store = QdrantVectorStore(collection="aiyykf-t10-smoke")
    if not store.available():
        import pytest

        pytest.skip("Qdrant unavailable")
    store.ensure_collection(dim=4)
    store.upsert([("p1", [0.1, 0.2, 0.3, 0.4], {"doc": "leave"})])
    hits = store.search([0.1, 0.2, 0.3, 0.4], k=1)
    assert hits and hits[0][0] == "p1"
    store.drop()


def test_rescue_keeps_single_leg_dominant_docs_in_topk() -> None:
    """QA 回归（D3）：单腿断层第一的块不得被另一腿稀释出 top-k。
    Found by /qa on 2026-10-24（rag-dev-009）。Report: .gstack/qa-reports/run-20261024-qa/"""
    from aiyykf.knowledge.retrieval import rescue_leg_tops

    rankings = {
        # A 是 BM25 断层第一，但 dense 腿把它排到 14 位 → RRF 后跌出 top-5
        "bm25": ["A", "B", "C", "D", "E", "F", "G"],
        "dense": ["H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T", "A"],
    }
    fused = ["B", "H", "I", "J", "K"]  # RRF 融合序：A 已跌出
    out = rescue_leg_tops(fused, rankings, k=5, per_leg=2)
    assert out[:5] == ["A", "B", "H", "I", "J"], out
    # 保底只取每腿前 2，且不重复
    assert len(out) == 5
