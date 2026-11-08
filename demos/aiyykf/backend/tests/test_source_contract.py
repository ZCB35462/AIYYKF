"""A9: the corpus contract and ingestion, tested on their own.

Plan 03 (T01/T02) promised 'tests/test_source_contract.py' and
'tests/test_source_ingest.py' and named them in the acceptance command.
Neither file ever existed.

The corpus is the RAG module's ground truth: the documents a question
can be answered from. Its contract is a **contract**, so the ingest side
has to enforce it — a document that is missing a required field must be
refused, not loaded with a default.

This file covers both halves:

    contract — what a valid document must declare;
    ingest   — that the loader really refuses the invalid ones.

The refusal tests matter more than the acceptance tests: a loader that
accepts a broken document produces answers nobody can trace back.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.knowledge.corpus import (
    REQUIRED_CATEGORIES,
    REQUIRED_FIELDS,
    CorpusError,
    content_hash,
    load_corpus,
    parse_frontmatter,
)

ASSET_ROOT = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"


def _write(root: Path, name: str, frontmatter: str, body: str = "正文。\n") -> Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\n{frontmatter}\n---\n{body}", encoding="utf-8")
    return p


def _full_frontmatter(**over) -> str:
    fields = {
        "doc_id": "leave-v1",
        "version": "v1",
        "title": "请假制度",
        "category": "leave",
        "status": "active",
        "effective_range": "2026-01-01~",
        "applicability_event": "员工请假",
        "read_scopes": "[CN-ALL]",
    }
    fields.update(over)
    return "\n".join(f"{k}: {v}" for k, v in fields.items())


# ---------------------------------------------------------------------------
# the contract itself
# ---------------------------------------------------------------------------


def test_the_required_fields_are_declared() -> None:
    assert REQUIRED_FIELDS
    for f in REQUIRED_FIELDS:
        assert isinstance(f, str) and f


def test_the_required_categories_are_declared() -> None:
    assert REQUIRED_CATEGORIES
    assert "leave" in REQUIRED_CATEGORIES


# ---------------------------------------------------------------------------
# the shipped corpus honours the contract
# ---------------------------------------------------------------------------


def test_the_shipped_corpus_loads() -> None:
    docs = load_corpus(ASSET_ROOT)
    assert docs


def test_every_shipped_document_declares_every_required_field() -> None:
    for doc in load_corpus(ASSET_ROOT):
        for f in REQUIRED_FIELDS:
            assert getattr(doc, f, None) not in (None, "", []), (doc.doc_id, f)


def test_the_shipped_corpus_covers_every_required_category() -> None:
    docs = load_corpus(ASSET_ROOT)
    assert {d.category for d in docs} >= set(REQUIRED_CATEGORIES)


def test_the_shipped_corpus_has_no_duplicate_doc_ids() -> None:
    ids = [d.doc_id for d in load_corpus(ASSET_ROOT)]
    assert len(ids) == len(set(ids))


def test_every_shipped_document_has_a_body() -> None:
    """空文档进了语料，就是一条永远答不了的问题。"""
    for doc in load_corpus(ASSET_ROOT):
        assert doc.body.strip(), doc.doc_id


# ---------------------------------------------------------------------------
# ingest: the loader must refuse what the contract forbids
# ---------------------------------------------------------------------------


def test_a_missing_frontmatter_is_refused(tmp_path: Path) -> None:
    p = tmp_path / "d.md"
    p.write_text("没有 frontmatter 的正文。\n", encoding="utf-8")
    with pytest.raises(CorpusError):
        parse_frontmatter(p.read_text(encoding="utf-8"), source=str(p))


def test_an_unterminated_frontmatter_is_refused(tmp_path: Path) -> None:
    p = tmp_path / "d.md"
    p.write_text("---\ndoc_id: x\n正文没有结束标记。\n", encoding="utf-8")
    with pytest.raises(CorpusError):
        parse_frontmatter(p.read_text(encoding="utf-8"), source=str(p))


def test_invalid_yaml_frontmatter_is_refused(tmp_path: Path) -> None:
    p = tmp_path / "d.md"
    p.write_text("---\n: : :\n  bad\n---\n正文。\n", encoding="utf-8")
    with pytest.raises(CorpusError):
        parse_frontmatter(p.read_text(encoding="utf-8"), source=str(p))


def test_frontmatter_that_is_not_a_mapping_is_refused(tmp_path: Path) -> None:
    p = tmp_path / "d.md"
    p.write_text("---\n- a\n- b\n---\n正文。\n", encoding="utf-8")
    with pytest.raises(CorpusError):
        parse_frontmatter(p.read_text(encoding="utf-8"), source=str(p))


def test_a_document_missing_a_required_field_is_refused(tmp_path: Path) -> None:
    """缺字段的文档必须被拒 —— 不能用默认值凑出一份「看起来合法」的文档。"""
    root = tmp_path / "corpus"
    fm = "\n".join(
        line
        for line in _full_frontmatter().split("\n")
        if not line.startswith("applicability_event:")
    )
    _write(root, "leave.md", fm)
    with pytest.raises(CorpusError) as exc:
        load_corpus(root)
    assert "applicability_event" in str(exc.value)


def test_an_empty_read_scope_list_is_refused(tmp_path: Path) -> None:
    """没有可读范围的文档 = 谁都能读 = 权限失效。"""
    root = tmp_path / "corpus"
    _write(root, "leave.md", _full_frontmatter(read_scopes="[]"))
    with pytest.raises(CorpusError):
        load_corpus(root)


def test_a_corpus_missing_a_category_is_refused(tmp_path: Path) -> None:
    """语料缺一类，检索就会在这一类上永远答不了 —— 加载时就要知道。"""
    root = tmp_path / "corpus"
    _write(root, "leave.md", _full_frontmatter())
    with pytest.raises(CorpusError) as exc:
        load_corpus(root)
    assert "categories" in str(exc.value)


def test_a_duplicate_doc_id_is_refused(tmp_path: Path) -> None:
    """重复的 doc_id 会让引用指向不确定的那一份。"""
    root = tmp_path / "corpus"
    for cat in REQUIRED_CATEGORIES:
        _write(
            root,
            f"{cat}.md",
            _full_frontmatter(doc_id=f"same-{cat}", category=cat),
        )
    # 把第二份的 doc_id 改成和第一份一样
    files = sorted(root.rglob("*.md"))
    second = files[1]
    first_id = "same-" + files[0].stem
    text = second.read_text(encoding="utf-8")
    second.write_text(
        text.replace(f"doc_id: same-{second.stem}", f"doc_id: {first_id}"),
        encoding="utf-8",
    )
    with pytest.raises(CorpusError) as exc:
        load_corpus(root)
    assert "duplicate doc_id" in str(exc.value)


def test_an_empty_corpus_directory_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir(parents=True)
    with pytest.raises(CorpusError):
        load_corpus(root)


def test_a_missing_corpus_directory_is_refused(tmp_path: Path) -> None:
    with pytest.raises(CorpusError):
        load_corpus(tmp_path / "nope")


# ---------------------------------------------------------------------------
# the content hash
# ---------------------------------------------------------------------------


def test_the_content_hash_ignores_line_ending_style() -> None:
    """同一个文档，CRLF 和 LF 必须是同一个 hash。"""
    a = content_hash("第一行\n第二行\n")
    b = content_hash("第一行\r\n第二行\n")
    assert a == b


def test_the_content_hash_ignores_trailing_whitespace() -> None:
    assert content_hash("正文\n") == content_hash("正文")


def test_the_content_hash_changes_when_the_body_changes() -> None:
    assert content_hash("正文 A\n") != content_hash("正文 B\n")
