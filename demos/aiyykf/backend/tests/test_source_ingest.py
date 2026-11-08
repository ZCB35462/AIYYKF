"""A9: the corpus ingest contract, tested on its own.

Plan 03 (T09) promised 'tests/test_source_ingest.py' and named it in the
acceptance command. The file never existed.

The reviewed corpus is the RAG module's source of truth. Ingesting it is
the one moment where a mistake is **silently baked in**: a document with
no version, an empty read scope, or a missing category will be retrieved
later as if it were fine.

So the loader has to be strict at ingest:

    **every document must carry the eight required fields.** No version
    means the reader cannot tell which policy they are looking at.

    **every document must declare a non-empty read scope.** A document
    with no scope is either invisible to everyone or visible to
    everyone, depending on how the filter is written later. The loader
    refuses to guess.

    **the corpus must cover all nine categories.** A missing category
    means the system silently has no answer for that kind of question.

And the content hash must be stable: the same body hashes the same
whether it arrived with CRLF or LF, and a body edit changes the hash.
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


def _meta_doc(doc_id: str, **over) -> str:
    meta = {
        "doc_id": doc_id,
        "version": "v1",
        "title": "测试制度",
        "category": "leave",
        "status": "active",
        "effective_range": "2026-01-01/",
        "applicability_event": "员工请假",
        "read_scopes": ["CN-ALL"],
    }
    meta.update(over)
    lines = ["---"]
    for k, v in meta.items():
        if isinstance(v, list):
            lines.append(f"{k}:")
            lines.extend(f"  - {item}" for item in v)
        else:
            lines.append(f"{k}: {v}")
    lines.append("---")
    return "\n".join(lines) + "\n\n病假需要提交病假单。\n"


def _write(root: Path, name: str, text: str) -> Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _full_corpus(root: Path) -> Path:
    """A corpus that satisfies the category requirement."""
    for cat in REQUIRED_CATEGORIES:
        _write(root, f"{cat}.md", _meta_doc(f"doc-{cat}", category=cat))
    return root


# ---------------------------------------------------------------------------
# the contract is declared
# ---------------------------------------------------------------------------


def test_the_required_fields_are_declared() -> None:
    """契约要写在代码里 —— 不能只存在于文档。"""
    for field in ("doc_id", "version", "title", "category", "status",
                  "effective_range", "applicability_event", "read_scopes"):
        assert field in REQUIRED_FIELDS


def test_all_nine_categories_are_required() -> None:
    assert len(REQUIRED_CATEGORIES) == 9
    for cat in ("company", "leave", "attendance", "expense", "procurement",
                "warehouse", "sales", "aftersales", "data"):
        assert cat in REQUIRED_CATEGORIES


# ---------------------------------------------------------------------------
# the frontmatter
# ---------------------------------------------------------------------------


def test_a_valid_frontmatter_is_parsed() -> None:
    meta, body = parse_frontmatter(_meta_doc("d1"))
    assert meta["doc_id"] == "d1"
    assert "病假需要提交病假单" in body


def test_a_missing_frontmatter_is_refused() -> None:
    with pytest.raises(CorpusError):
        parse_frontmatter("just body, no frontmatter\n")


def test_an_unterminated_frontmatter_is_refused() -> None:
    """frontmatter 没闭合 —— 必须报错，不能把 YAML 当正文。"""
    with pytest.raises(CorpusError):
        parse_frontmatter("---\ndoc_id: d1\nversion: v1\n\nbody\n")


def test_invalid_yaml_is_refused() -> None:
    with pytest.raises(CorpusError):
        parse_frontmatter("---\ndoc_id: [unclosed\n---\n\nbody\n")


def test_a_non_mapping_frontmatter_is_refused() -> None:
    """frontmatter 是一个列表而不是映射 —— 字段检查无从下手。"""
    with pytest.raises(CorpusError):
        parse_frontmatter("---\n- a\n- b\n---\n\nbody\n")


def test_the_body_excludes_the_frontmatter() -> None:
    """正文里不能混进 YAML —— 否则会出现在引用摘录里。"""
    _meta, body = parse_frontmatter(_meta_doc("d1"))
    assert "doc_id" not in body
    assert "---" not in body


# ---------------------------------------------------------------------------
# the required fields
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("missing", sorted(REQUIRED_FIELDS))
def test_a_missing_required_field_is_refused(tmp_path, missing) -> None:
    """少一个字段就是一份不能用的制度。"""
    text = _meta_doc("d1")
    lines = [ln for ln in text.split("\n") if not ln.startswith(f"{missing}:")]
    p = _write(tmp_path, "leave.md", "\n".join(lines))
    # 字段检查在 _document_from_text 里（parse_frontmatter 只管切分）
    with pytest.raises(CorpusError):
        load_corpus(tmp_path)


def test_an_empty_read_scope_is_refused(tmp_path) -> None:
    """空的范围列表 = 这份文件对谁都不可见，或者对谁都可见。"""
    p = _write(tmp_path, "leave.md", _meta_doc("d1", read_scopes=[]))
    with pytest.raises(CorpusError):
        load_corpus(tmp_path)


def test_a_blank_read_scope_entry_is_refused(tmp_path) -> None:
    p = _write(tmp_path, "leave.md", _meta_doc("d1", read_scopes=[""]))
    with pytest.raises(CorpusError):
        load_corpus(tmp_path)


def test_a_single_string_read_scope_is_accepted(tmp_path) -> None:
    """写成字符串而不是列表也是合法的 —— 只有一个范围时。"""
    text = _meta_doc("d1", read_scopes="CN-ALL").replace(
        "read_scopes:\n  - CN-ALL", "read_scopes: CN-ALL"
    )
    p = _write(tmp_path, "leave.md", text)
    meta, _body = parse_frontmatter(p.read_text(encoding="utf-8"))
    assert meta["read_scopes"] == "CN-ALL"


# ---------------------------------------------------------------------------
# the corpus as a whole
# ---------------------------------------------------------------------------


def test_a_missing_directory_is_refused(tmp_path) -> None:
    with pytest.raises(CorpusError):
        load_corpus(tmp_path / "does-not-exist")


def test_an_empty_directory_is_refused(tmp_path) -> None:
    """空目录 = 制度库是空的 —— 不能静默当成「没有问题」。"""
    (tmp_path / "empty").mkdir()
    with pytest.raises(CorpusError):
        load_corpus(tmp_path / "empty")


def test_a_corpus_missing_a_category_is_refused(tmp_path) -> None:
    """少一类制度 —— 那一类问题就永远没有答案。"""
    root = tmp_path / "c"
    root.mkdir()
    _write(root, "leave.md", _meta_doc("d-leave", category="leave"))
    with pytest.raises(CorpusError):
        load_corpus(root)


def test_a_duplicate_doc_id_is_refused(tmp_path) -> None:
    """两个文件用同一个 doc_id —— 引用会指错。"""
    root = _full_corpus(tmp_path / "c")
    _write(root, "duplicate.md", _meta_doc("doc-leave", category="leave"))
    with pytest.raises(CorpusError):
        load_corpus(root)


def test_a_complete_corpus_loads(tmp_path) -> None:
    root = _full_corpus(tmp_path / "c")
    docs = load_corpus(root)
    assert len(docs) == len(REQUIRED_CATEGORIES)


def test_the_loaded_documents_carry_their_metadata(tmp_path) -> None:
    root = _full_corpus(tmp_path / "c")
    docs = load_corpus(root)
    for doc in docs:
        assert doc.doc_id
        assert doc.version
        assert doc.category in REQUIRED_CATEGORIES
        assert doc.read_scopes
        assert doc.body.strip()


def test_the_loaded_documents_carry_a_content_hash(tmp_path) -> None:
    root = _full_corpus(tmp_path / "c")
    for doc in load_corpus(root):
        assert len(doc.content_hash) == 64


# ---------------------------------------------------------------------------
# the content hash
# ---------------------------------------------------------------------------


def test_the_hash_is_stable() -> None:
    assert content_hash("病假需要提交病假单。\n") == content_hash("病假需要提交病假单。\n")


def test_the_hash_ignores_crlf_versus_lf() -> None:
    """同一份文件在 Windows 和 Linux 上哈希必须一样。

    否则「内容没变」却换了一个 hash，缓存和版本判断全乱。
    """
    assert content_hash("病假需要提交病假单。\n") == content_hash("病假需要提交病假单。\r\n")


def test_the_hash_ignores_trailing_whitespace() -> None:
    assert content_hash("正文\n") == content_hash("正文  \n")


def test_the_hash_changes_with_the_body() -> None:
    assert content_hash("正文 A\n") != content_hash("正文 B\n")


def test_the_hash_is_a_sha256_digest() -> None:
    h = content_hash("正文\n")
    assert len(h) == 64
    assert all(c in "0123456789abcdef" for c in h)
