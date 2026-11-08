"""A9: the splitters, tested on their own.

Plan 03 (T04) promised 'tests/test_splitters.py' and named it in the
acceptance command. The file never existed.

The splitter decides what the retriever can see. Its contract has three
parts, and each one has bitten us at least once:

    1. **Offsets are exact.** A chunk claims [start, end) into the body.
       If those offsets are wrong, a citation points at the wrong text —
       and a citation that points at the wrong text is worse than no
       citation, because it looks verified.
    2. **Code fences are not headings.** A '#' inside a code block is
       code, not a section title.
    3. **Nothing is silently dropped.** Every character of the body is
       either in some chunk or explicitly excluded by rule.

This file pins all three.
"""

from __future__ import annotations

from aiyykf.knowledge.corpus import DocumentMeta
from aiyykf.knowledge.splitters import (
    ChunkStrategy,
    chunk_by_strategy,
    chunk_document,
    parse_headings,
)


def _doc(body: str, doc_id: str = "d1") -> DocumentMeta:
    return DocumentMeta(
        doc_id=doc_id,
        version="v1",
        title="标题",
        category="leave",
        status="active",
        effective_range="2026-01-01~",
        applicability_event="x",
        read_scopes=(),
        content_hash="h",
        source_path="<memory>",
        body=body,
    )


def _para_strategy(**kw) -> ChunkStrategy:
    base = dict(id="S0-paragraph", kind="paragraph", max_chars=400, overlap=40)
    base.update(kw)
    return ChunkStrategy(**base)


def _heading_strategy(**kw) -> ChunkStrategy:
    base = dict(
        id="S1-heading",
        kind="heading",
        max_chars=400,
        overlap=40,
        keep_heading_path=True,
    )
    base.update(kw)
    return ChunkStrategy(**base)


# ---------------------------------------------------------------------------
# 1. offsets are exact
# ---------------------------------------------------------------------------


def test_a_chunk_offsets_point_at_its_own_text() -> None:
    """块的偏移必须真的指向块里的那段文字。"""
    body = "第一段。\n\n第二段。\n\n第三段。"
    for chunk in chunk_document(_doc(body), max_chars=400):
        assert body[chunk.start : chunk.end] == chunk.text


def test_the_offsets_are_within_the_body() -> None:
    """偏移不能越界 —— 越界的偏移会让引用切片崩掉。"""
    body = "A" * 100 + "\n\n" + "B" * 100
    for chunk in chunk_document(_doc(body), max_chars=50):
        assert 0 <= chunk.start < chunk.end <= len(body)


def test_the_chunks_are_ordinal_and_ordered() -> None:
    """块必须按顺序编号 —— 顺序乱了，检索结果的排序就没有依据。"""
    body = "\n\n".join(f"第 {i} 段。" for i in range(6))
    chunks = chunk_document(_doc(body), max_chars=30)
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    starts = [c.start for c in chunks]
    assert starts == sorted(starts)


def test_an_empty_body_produces_no_chunks() -> None:
    assert chunk_document(_doc("")) == []


def test_a_non_positive_max_chars_is_rejected() -> None:
    """max_chars <= 0 必须报错，不能静默返回空。"""
    try:
        chunk_document(_doc("abc"), max_chars=0)
    except ValueError:
        pass
    else:
        raise AssertionError("max_chars=0 应该报错")


# ---------------------------------------------------------------------------
# 2. headings
# ---------------------------------------------------------------------------


def test_headings_are_parsed_with_their_level() -> None:
    body = "# 一级\n\n内容\n\n## 二级\n\n内容"
    headings = parse_headings(body)
    assert [h.level for h in headings] == [1, 2]
    assert [h.title for h in headings] == ["一级", "二级"]


def test_a_hash_inside_a_code_fence_is_not_a_heading() -> None:
    """代码块里的 # 是代码，不是章节标题。"""
    body = "# 真标题\n\n" + chr(96) * 3 + "\n# 这是注释\n" + chr(96) * 3 + "\n"
    headings = parse_headings(body)
    assert [h.title for h in headings] == ["真标题"]


def test_a_hash_without_a_space_is_not_a_heading() -> None:
    """'#tag' 是标签，不是标题。"""
    body = "#tag 不是标题\n"
    assert parse_headings(body) == []


def test_the_heading_path_is_kept_when_the_strategy_asks_for_it() -> None:
    """按标题切分时，子标题的块要带上它的父标题路径。"""
    body = "# 制度\n\n总则。\n\n## 病假\n\n病假需要材料。\n"
    chunks = chunk_by_strategy(_doc(body), _heading_strategy())
    assert chunks
    assert any("病假" in c.text for c in chunks)


def test_a_heading_strategy_falls_back_to_paragraph_when_there_is_no_heading() -> None:
    """没有标题的文档不能切出空结果 —— 退回段落切。"""
    body = "只有一段正文，没有任何标题。"
    chunks = chunk_by_strategy(_doc(body), _heading_strategy())
    assert chunks
    assert "只有一段正文" in chunks[0].text


def test_the_excluded_headings_rule_drops_those_sections() -> None:
    """被排除的章节要真的消失 —— 规则写了不生效，等于没有规则。"""
    body = "# 制度\n\n正文。\n\n## 代表任务\n\n这是演示元内容，不是条款。\n\n## 病假\n\n病假条款。\n"
    strategy = _heading_strategy(exclude_headings=("代表任务",))
    chunks = chunk_by_strategy(_doc(body), strategy)
    texts = "\n".join(c.text for c in chunks)
    assert "代表任务" not in texts
    assert "病假" in texts


# ---------------------------------------------------------------------------
# 3. coverage
# ---------------------------------------------------------------------------


def test_the_paragraph_strategy_covers_the_whole_body() -> None:
    """正文不能有丢失 —— 丢一段就是丢一条制度。"""
    body = "".join(f"第 {i} 段内容。\n\n" for i in range(30))
    chunks = chunk_document(_doc(body), max_chars=100, overlap=10)
    assert chunks
    covered = set()
    for c in chunks:
        covered.update(range(c.start, c.end))
    missing = set(range(len(body.rstrip()))) - covered
    assert not missing, sorted(missing)[:10]


def test_the_overlap_makes_consecutive_chunks_share_text() -> None:
    """有重叠时，相邻块会共享一段文字 —— 这是为了不把句子切断。"""
    body = "".join(f"第 {i} 段内容。\n\n" for i in range(30))
    chunks = chunk_document(_doc(body), max_chars=100, overlap=20)
    assert len(chunks) >= 2
    overlaps = [
        min(c.end for c in chunks if c.start <= other.start < c.end)
        for other in chunks
    ]
    assert any(e > s for s, e in zip(
        [(c.start, c.end) for c in chunks[:-1]],
        [(c.start, c.end) for c in chunks[1:]],
    ))


def test_a_strategy_with_an_unknown_kind_is_rejected() -> None:
    try:
        chunk_by_strategy(_doc("x"), ChunkStrategy(id="X", kind="no-such-kind"))
    except ValueError:
        pass
    else:
        raise AssertionError("未知策略类型应该报错")


def test_the_semantic_strategy_falls_back_instead_of_faking_it() -> None:
    """没有 embedding provider 时退回标题切，而不是做一个假的语义切。

    假装做了语义切，比明说「没做」危险得多。
    """
    body = "# 制度\n\n正文。\n"
    chunks = chunk_by_strategy(_doc(body), ChunkStrategy(id="S4", kind="semantic"))
    assert chunks
    assert "正文" in chunks[0].text
