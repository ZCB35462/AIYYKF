"""T09 reviewed corpus: nine categories, required metadata, stable content_hash."""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.knowledge.corpus import (
    REQUIRED_CATEGORIES,
    REQUIRED_FIELDS,
    CorpusError,
    content_hash,
    load_corpus,
)

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"


def _write_doc(path: Path, meta: dict[str, object], body: str = "\n# 条款\n\n正文。\n") -> None:
    lines = ["---"]
    for key, value in meta.items():
        if isinstance(value, list):
            lines.append(f"{key}:")
            for item in value:
                lines.append(f"  - {item}")
        else:
            lines.append(f"{key}: {value}")
    lines.append("---")
    path.write_text("\n".join(lines) + body, encoding="utf-8")


def _full_meta(category: str, doc_id: str = "POL-TEST-000") -> dict[str, object]:
    return {
        "doc_id": doc_id,
        "version": "1.0",
        "title": f"测试制度-{category}",
        "category": category,
        "status": "effective",
        "effective_range": "2026-01-01/2026-12-31",
        "applicability_event": "测试事件",
        "read_scopes": ["employee"],
    }


def test_corpus_has_all_nine_categories() -> None:
    docs = load_corpus(CORPUS_DIR)
    categories = {d.category for d in docs}
    assert categories == set(REQUIRED_CATEGORIES)
    assert len(docs) >= 9
    for doc in docs:
        for field in REQUIRED_FIELDS:
            value = getattr(doc, field)
            assert value not in (None, "", ()), f"{doc.doc_id}: empty {field}"


def test_missing_required_field_is_rejected(tmp_path: Path) -> None:
    for category in REQUIRED_CATEGORIES:
        meta = _full_meta(category, doc_id=f"POL-{category.upper()}-1")
        meta.pop("applicability_event")
        _write_doc(tmp_path / f"{category}.md", meta)
    with pytest.raises(CorpusError) as exc:
        load_corpus(tmp_path)
    assert "applicability_event" in str(exc.value)


def test_missing_category_is_rejected(tmp_path: Path) -> None:
    for category in REQUIRED_CATEGORIES:
        if category == "leave":
            continue
        _write_doc(
            tmp_path / f"{category}.md",
            _full_meta(category, doc_id=f"POL-{category.upper()}-1"),
        )
    with pytest.raises(CorpusError) as exc:
        load_corpus(tmp_path)
    assert "leave" in str(exc.value)


def test_content_hash_is_stable_across_loads() -> None:
    first = {d.doc_id: d.content_hash for d in load_corpus(CORPUS_DIR)}
    second = {d.doc_id: d.content_hash for d in load_corpus(CORPUS_DIR)}
    assert first == second
    assert all(len(h) == 64 for h in first.values())
    doc = load_corpus(CORPUS_DIR)[0]
    assert doc.content_hash == content_hash(doc.body)


def test_representative_tasks_for_hr_family() -> None:
    """请假/考勤/报销语料各自含可回答、缺条件、跨版本三变体任务。"""
    docs = {d.category: d for d in load_corpus(CORPUS_DIR)}
    for category in ("leave", "attendance", "expense"):
        body = docs[category].body
        assert "代表任务" in body
        for variant in ("可回答", "缺条件", "跨版本"):
            assert variant in body, f"{category} missing variant {variant}"
