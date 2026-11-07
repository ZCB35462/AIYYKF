"""E2 retrieval switch: production embedding upgrades ask E0 → E2; hash stays E0."""

from __future__ import annotations

from pathlib import Path

from aiyykf.knowledge.answer import answer_policy_question
from aiyykf.knowledge.corpus import DocumentMeta
from aiyykf.knowledge.embeddings import HashEmbeddingProvider

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"

QUESTION = "请病假连续两天需要什么材料？"


class FakeProdEmbedding:
    """Deterministic production-quality stand-in: no network, real switch."""

    profile_id = "fake-prod/v1"
    production_quality = True

    def embed(self, texts):
        out = []
        for t in texts:
            vec = [0.0] * 8
            for i, b in enumerate(t.encode("utf-8")):
                vec[i % 8] += float((b % 7) - 3)
            out.append(vec)
        return out


def _doc(doc_id, category="leave", body=None) -> DocumentMeta:
    return DocumentMeta(
        doc_id=doc_id,
        version="1.0",
        title=f"测试制度-{doc_id}",
        category=category,
        status="effective",
        effective_range="2026-01-01/2026-12-31",
        applicability_event="请假申请提交日",
        read_scopes=("employee",),
        content_hash="0" * 64,
        source_path=f"<memory:{doc_id}>",
        body=body or f"\n# 条款\n\n{doc_id} 病假连续两天及以上需提供医院证明等材料。\n",
    )


def _write_corpus(root: Path, *docs: DocumentMeta) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    written = {d.category for d in docs}
    stubs = [
        _doc(f"POL-STUB-{c.upper()}", category=c, body=f"\n# {c} stub\n\n占位条款。\n")
        for c in (
            "company", "leave", "attendance", "expense",
            "procurement", "warehouse", "sales", "aftersales", "data",
        )
        if c not in written
    ]
    for d in (*docs, *stubs):
        lines = [
            "---",
            f"doc_id: {d.doc_id}",
            'version: "1.0"',
            f"title: {d.title}",
            f"category: {d.category}",
            f"status: {d.status}",
            f"effective_range: {d.effective_range}",
            f"applicability_event: {d.applicability_event}",
            "read_scopes:",
            "  - employee",
            "---",
            d.body,
        ]
        (root / f"{d.doc_id}.md").write_text("\n".join(lines), encoding="utf-8")
    return root


def test_default_is_e0_bm25(tmp_path):
    corpus = _write_corpus(tmp_path / "corpus", _doc("POL-LEAVE-001"))
    out = answer_policy_question(QUESTION, corpus)
    assert out["mode"] == "answered"
    assert out["retrieved"]
    assert all(h["profile_id"] == "E0-bm25" for h in out["retrieved"])
    assert all(h["score_kind"] == "bm25" for h in out["retrieved"])


def test_hash_provider_stays_e0(tmp_path):
    corpus = _write_corpus(tmp_path / "corpus", _doc("POL-LEAVE-001"))
    out = answer_policy_question(
        QUESTION, corpus, embedding_provider=HashEmbeddingProvider()
    )
    # hash-v1 is not production quality — no E2 claim over a lexical hash
    assert all(h["profile_id"] == "E0-bm25" for h in out["retrieved"])


def test_production_provider_switches_to_e2(tmp_path):
    corpus = _write_corpus(tmp_path / "corpus", _doc("POL-LEAVE-001"))
    out = answer_policy_question(
        QUESTION, corpus, embedding_provider=FakeProdEmbedding()
    )
    assert out["mode"] == "answered"
    assert out["retrieved"]
    assert all(h["profile_id"] == "E2-rrf/fake-prod/v1" for h in out["retrieved"])
    assert all(h["score_kind"] == "rrf" for h in out["retrieved"])
    # citations still grounded and deduplicated
    assert out["citations"] and out["citations"][0]["doc_id"]


def test_real_corpus_default_e0(tmp_path):
    out = answer_policy_question(QUESTION, CORPUS_DIR)
    assert out["mode"] == "answered"
    assert all(h["profile_id"] == "E0-bm25" for h in out["retrieved"])
