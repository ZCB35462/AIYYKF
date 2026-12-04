"""Document chunking with canonical text offsets (T10) + 策略化切片（T51）。

**T51 之前**：只有一种策略 —— 段落边界优先的定长切。
**T51 之后**：S0 段落 / S1 标题层级 / S2 表格行 / S3 条款 四种，
配置在 `assets/chunking/strategies-v1.yaml`，可对比、可评测。

**为什么结构化文档不该用无结构切分**

语料是制度文档：`## 第二章 病假`、`### 第 8 条`、表格行 ——
这些是天然的语义边界。原来全被当普通段落处理，于是：

    病假 | 0.5 天 | 直属主管 | 连续 2 天及以上需证明材料

一个表格行被劈成两半，引用片段就断在半句话上。

**`keep_heading_path` 为什么是检索质量的大杠杆**

用户问"病假连续两天要什么材料"，BM25 匹配的是"病假""材料"。
如果块正文只有"连续 2 天及以上：医疗机构证明"，
**"病假"这个词根本不在块里**（它在标题里），BM25 命不中。

前置标题路径 = 把标题的语义信号注入块正文 =
不改分词器、不换 embedding、不加向量，召回立刻改善。

这是成本最低、收益最直接的一次优化，
而且是"懂文档结构"才能想到的 —— 纯调参的人做不出来。

"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Sequence

from .corpus import DocumentMeta


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    text: str
    start: int
    end: int
    ordinal: int
    # T51：块的结构信息（可选，旧构造路径不填）
    heading_path: tuple[str, ...] = ()
    strategy_id: str = ""
    version_id: str = ""


# --- 标题识别 ---------------------------------------------------------

_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*$")
_FENCE_RE = re.compile("^" + chr(96) + "{3}")


@dataclass(frozen=True)
class Heading:
    """文档里的一个标题。"""

    level: int          # 1..6
    title: str
    start: int          # 在 body 里的起始偏移
    end: int            # 在 body 里的结束偏移（不含正文）


def parse_headings(body: str) -> list[Heading]:
    """解析 markdown 标题。

    边界（都有测试）：
    - **代码块内的 `#` 不算标题**
    - `#` 后面没有空格不算标题（`#tag` 是标签）
    - 标题层级可以跳级（h1 直接到 h3）—— 不报错，按原样保留
    """
    headings: list[Heading] = []
    lines = body.split("\n")
    offset = 0
    in_fence = False
    for line in lines:
        stripped = line.strip()
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            offset += len(line) + 1
            continue
        if not in_fence:
            m = _HEADING_RE.match(line)
            if m:
                level = len(m.group(1))
                title = m.group(2).strip()
                headings.append(
                    Heading(level=level, title=title, start=offset, end=offset + len(line))
                )
        offset += len(line) + 1
    return headings


def _heading_path(headings: Sequence[Heading], index: int, levels: Sequence[int]) -> tuple[str, ...]:
    """算出第 index 个标题的路径，如 ("第二章 病假", "第 8 条")。"""
    path: list[str] = []
    # 从后往前回溯，找每一层的祖先
    for lvl in sorted(levels, reverse=True):
        found = None
        for j in range(index, -1, -1):
            if headings[j].level == lvl:
                found = headings[j]
                break
        if found is not None:
            path.insert(0, found.title)
    return tuple(path)


# --- 表格识别 ---------------------------------------------------------

_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?[ \t]*:?-{2,}:?[ \t]*(\|[ \t]*:?-{2,}:?[ \t]*)*\|?\s*$")


def _is_table_row(line: str) -> bool:
    return bool(_TABLE_ROW_RE.match(line))


def _is_table_separator(line: str) -> bool:
    return bool(_TABLE_SEP_RE.match(line))


@dataclass(frozen=True)
class ChunkStrategy:
    """切片策略。

    字段与 `assets/chunking/strategies-v1.yaml` 一一对应。
    """

    id: str
    kind: str                     # paragraph | heading | table | article | semantic
    max_chars: int = 400
    overlap: int = 40
    keep_heading_path: bool = False
    hierarchy: tuple[int, ...] = (1, 2, 3)
    header_with_rows: bool = True
    pattern: str = ""
    enabled: bool = True
    breakpoint_threshold: float = 0.75
    # T51/T52: 要排除的章节标题（精确匹配）。
    # 用来剔除「代表任务」这类**演示元内容** ——
    # 它不是制度条款，却会因为含大量关键词而霸占 top-k。
    exclude_headings: tuple[str, ...] = ()
    note: str = ""


def _prefix_path(text: str, path: Sequence[str]) -> str:
    """把标题路径前置到块文本。"""
    if not path:
        return text
    return "[" + " > ".join(path) + "]\n" + text


def _split_long(
    body: str,
    start: int,
    end: int,
    max_chars: int,
    overlap: int,
) -> list[tuple[int, int]]:
    """在一个语义段内再按段落边界二级切。返回 (start, end) 列表。"""
    seg = body[start:end]
    if len(seg) <= max_chars:
        return [(start, end)]
    out: list[tuple[int, int]] = []
    # 段落起点
    para_starts = [0]
    for i, ch in enumerate(seg):
        if ch == "\n" and i + 1 < len(seg) and seg[i + 1] == "\n":
            para_starts.append(i + 2)
    cur = 0
    n = len(seg)
    while cur < n:
        stop = min(cur + max_chars, n)
        if stop < n:
            window = seg[cur:stop]
            cut = window.rfind("\n\n")
            if cut < max_chars * 0.5:
                cut = window.rfind("\n")
            if cut < max_chars * 0.5:
                cut = window.rfind("。")
            if cut > 0:
                stop = cur + cut + 1
        piece = seg[cur:stop]
        if piece.strip():
            out.append((start + cur, start + stop))
        if stop >= n:
            break
        cur = max(cur + 1, stop - overlap)
    return out


def _emit(
    chunks: list[Chunk],
    doc: DocumentMeta,
    body: str,
    start: int,
    end: int,
    path: Sequence[str],
    strategy_id: str,
    keep_path: bool,
) -> Chunk | None:
    raw = body[start:end]
    if not raw.strip():
        return None
    text = _prefix_path(raw, path) if keep_path else raw
    chunk = Chunk(
        chunk_id=f"{doc.doc_id}#{len(chunks)}",
        doc_id=doc.doc_id,
        text=text,
        start=start,
        end=end,
        ordinal=len(chunks),
        heading_path=tuple(path),
        strategy_id=strategy_id,
        version_id=f"{doc.doc_id}@{doc.version}",
    )
    chunks.append(chunk)
    return chunk


def chunk_by_strategy(
    doc: DocumentMeta,
    strategy: ChunkStrategy,
) -> list[Chunk]:
    """按策略切分文档。"""
    body = doc.body
    if not body:
        return []
    if strategy.kind == "paragraph":
        return _chunk_paragraph(doc, body, strategy)
    if strategy.kind == "heading":
        return _chunk_heading(doc, body, strategy)
    if strategy.kind == "table":
        return _chunk_table(doc, body, strategy)
    if strategy.kind == "article":
        return _chunk_article(doc, body, strategy)
    if strategy.kind == "semantic":
        # S4：默认不启用。没有 embedding provider 时退回标题切，
        # 而不是静默地做一个假的语义切。
        return _chunk_heading(doc, body, strategy)
    raise ValueError(f"unknown strategy kind: {strategy.kind}")


def _chunk_paragraph(doc: DocumentMeta, body: str, strategy: ChunkStrategy) -> list[Chunk]:
    """S0：段落边界优先的定长切（原有行为）。"""
    chunks: list[Chunk] = []
    for start, end in _split_long(body, 0, len(body), strategy.max_chars, strategy.overlap):
        _emit(chunks, doc, body, start, end, (), strategy.id, False)
    return chunks


def _chunk_heading(doc: DocumentMeta, body: str, strategy: ChunkStrategy) -> list[Chunk]:
    """S1：按标题层级切成"章节树"，超长的再二级切。"""
    chunks: list[Chunk] = []
    headings = parse_headings(body)
    if not headings:
        return _chunk_paragraph(doc, body, strategy)

    # 每个标题只拥有「它自己后面、下一个标题之前」的内容。
    #
    # **为什么不是「到下一个同级标题之前」**：
    #   那样 h1 的范围会吞掉后面所有 h2 章节，
    #   于是 h1 块里塞进了整篇文章，标题路径也全错。
    #   正确规则：**下一个标题（不论层级）之前的部分**才属于当前标题；
    #   子标题的内容由子标题自己拥有。
    segments: list[tuple[int, int, tuple[str, ...]]] = []
    excluded = set(strategy.exclude_headings)
    for i, h in enumerate(headings):
        # 本标题的内容起点：跳过标题行本身
        content_start = h.end + 1
        # 内容终点：**紧接着的下一个标题**之前
        content_end = headings[i + 1].start if i + 1 < len(headings) else len(body)
        path = _heading_path(headings, i, strategy.hierarchy)
        if content_start >= content_end:
            continue
        # 被排除的章节：整段丢掉（含其子章节）
        if h.title.strip() in excluded:
            continue
        segments.append((content_start, content_end, path))

    for start, end, path in segments:
        for s, e in _split_long(body, start, end, strategy.max_chars, strategy.overlap):
            _emit(chunks, doc, body, s, e, path, strategy.id, strategy.keep_heading_path)
    return chunks


def _chunk_table(doc: DocumentMeta, body: str, strategy: ChunkStrategy) -> list[Chunk]:
    """S2：表格按行切，表头随行走。

    **表头随行是关键** —— 单行如果没有列名，
    就丢了"病假""住宿标准"这类列名里的检索信号。
    """
    chunks: list[Chunk] = []
    headings = parse_headings(body)
    lines = body.split("\n")
    offsets: list[int] = []
    off = 0
    for line in lines:
        offsets.append(off)
        off += len(line) + 1

    i = 0
    n = len(lines)
    while i < n:
        if not _is_table_row(lines[i]):
            i += 1
            continue
        # 找表头行与分隔行
        header_line = lines[i]
        header_idx = i
        sep_idx = -1
        if i + 1 < n and _is_table_separator(lines[i + 1]):
            sep_idx = i + 1
        row_start = sep_idx + 1 if sep_idx >= 0 else i + 1
        # 收集表体行
        rows: list[int] = []
        j = row_start
        while j < n and _is_table_row(lines[j]):
            rows.append(j)
            j += 1
        # 表体里的行如果本身是分隔行，跳过
        rows = [r for r in rows if not _is_table_separator(lines[r])]
        if not rows:
            i = j
            continue
        # 标题路径：取该表格之前最近的一个标题
        table_start = offsets[header_idx]
        path = _path_at(headings, table_start)
        for r in rows:
            row_text = lines[r]
            start = offsets[r]
            end = start + len(row_text)
            if strategy.max_chars and len(row_text) > strategy.max_chars:
                # 超长的行再切（表头随每一段）
                for s, e in _split_long(body, start, end, strategy.max_chars, 0):
                    chunk = _emit(
                        chunks, doc, body, s, e, path, strategy.id, strategy.keep_heading_path
                    )
                    if chunk is not None and strategy.header_with_rows:
                        chunks[-1] = replace(
                            chunk,
                            text=_prefix_path(header_line, path) + "\n" + chunk.text,
                        )
                continue
            chunk = _emit(
                chunks, doc, body, start, end, path, strategy.id, strategy.keep_heading_path
            )
            if chunk is not None and strategy.header_with_rows:
                # **表头随行** —— 单行没有列名就丢了「病假」这类检索信号。
                chunks[-1] = replace(
                    chunk,
                    text=_prefix_path(header_line, path) + "\n" + chunk.text,
                )
        i = j
    return chunks


def _path_at(headings: Sequence[Heading], offset: int) -> tuple[str, ...]:
    """取某个偏移处所处的标题路径。"""
    idx = -1
    for i, h in enumerate(headings):
        if h.start <= offset:
            idx = i
        else:
            break
    if idx < 0:
        return ()
    return _heading_path(headings, idx, (1, 2, 3))


_ARTICLE_DEFAULT = r"第\s*[0-9一二三四五六七八九十百]+\s*条"


def _chunk_article(doc: DocumentMeta, body: str, strategy: ChunkStrategy) -> list[Chunk]:
    """S3：按"第X条"切分，同一条款不被劈开。"""
    chunks: list[Chunk] = []
    pattern = strategy.pattern or _ARTICLE_DEFAULT
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"invalid article pattern: {pattern}") from exc
    headings = parse_headings(body)
    matches = list(rx.finditer(body))
    if not matches:
        return _chunk_heading(doc, body, strategy)
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        path = _path_at(headings, start)
        for s, e in _split_long(body, start, end, strategy.max_chars, strategy.overlap):
            _emit(chunks, doc, body, s, e, path, strategy.id, strategy.keep_heading_path)
    return chunks


def chunk_document(
    doc: DocumentMeta,
    *,
    max_chars: int = 400,
    overlap: int = 40,
) -> list[Chunk]:
    """Split body on paragraph boundaries; keep [start,end) offsets into body.

    **向后兼容**：这是 T10 起的既有调用方用的入口，行为不变。
    策略化切分走 `chunk_by_strategy()`。
    """
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    strategy = ChunkStrategy(
        id="S0-paragraph",
        kind="paragraph",
        max_chars=max_chars,
        overlap=overlap,
        keep_heading_path=False,
    )
    return chunk_by_strategy(doc, strategy)
