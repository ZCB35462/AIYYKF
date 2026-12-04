"""Explicit policy topics must not collect generic cross-domain matches."""

from __future__ import annotations

from pathlib import Path

from aiyykf.knowledge.answer import answer_policy_question

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"


def test_explicit_leave_type_drops_generic_material_matches() -> None:
    out = answer_policy_question(
        "请病假连续两天需要什么材料？",
        CORPUS_DIR,
        ctx=None,
    )

    assert out["mode"] == "answered", out["answer"]
    cited_doc_ids = {citation["doc_id"] for citation in out["citations"]}
    assert cited_doc_ids == {"POL-LEAVE-002"}
    assert any(
        limitation.get("reason") == "topic_category"
        for limitation in out.get("limitations", [])
    )
    assert "多个同时生效的制度版本" not in out["answer"]


def test_current_rule_question_prefers_operative_chunk_over_version_table() -> None:
    out = answer_policy_question(
        "待检的库存能卖吗？盘点差异要谁签字？超过多少钱还要加签？",
        CORPUS_DIR,
        ctx=None,
    )

    assert out["mode"] == "answered", out["answer"]
    assert "待检不得计入可售" in out["answer"]
    assert "仓管 + 财务双签" in out["answer"]
    assert all(
        "第五章 版本差异" not in citation["heading_path"]
        for citation in out["citations"]
    )
