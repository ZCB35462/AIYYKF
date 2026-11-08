"""T51 切片策略测试。

守三件事：
1. 结构化文档按语义边界切（表格行不被劈开、同一条款不被劈开）
2. keep_heading_path 真的把标题路径前置到块文本
3. max_chars 全局只有一处定义 —— 原来 answer.py 的 360 与
   splitters.py 的 400 两处不一致，改参数会改错地方
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from aiyykf.core.assets import corpus_dir
from aiyykf.knowledge.chunking_config import load_chunking_config
from aiyykf.knowledge.corpus import DocumentMeta, load_corpus
from aiyykf.knowledge.splitters import (
    ChunkStrategy,
    chunk_by_strategy,
    chunk_document,
    parse_headings,
)

BACKEND_SRC = Path(__file__).resolve().parents[1] / "src"

FENCE = chr(96) * 3


def _doc(body: str, doc_id: str = "POL-TEST-001") -> DocumentMeta:
    return DocumentMeta(
        doc_id=doc_id,
        version="1.0",
        title="测试文档",
        category="expense",
        status="effective",
        effective_range="2026-01-01/2026-12-31",
        applicability_event="提交日",
        read_scopes=("employee",),
        content_hash="h",
        source_path="t.md",
        body=body,
    )


SAMPLE = "\n".join(
    [
        "# 制度标题",
        "",
        "## 第二章 病假",
        "",
        "| 类型 | 最小申请单位 | 备注 |",
        "|---|---|---|",
        "| 事假 | 0.5 天 | 连续 3 天及以上需部门负责人加签 |",
        "| 病假 | 0.5 天 | 连续 2 天及以上需证明材料 |",
        "",
        "## 第三章 补卡",
        "",
        "1. 因设备故障漏打卡的，可在五个自然日内提交补卡申请。",
        "2. 每人每自然月补卡不超过 3 次。",
    ]
)


# --- 标题解析的边界 ---


def test_headings_are_parsed_with_levels() -> None:
    hs = parse_headings(SAMPLE)
    assert [h.title for h in hs] == ["制度标题", "第二章 病假", "第三章 补卡"]
    assert [h.level for h in hs] == [1, 2, 2]


def test_a_hash_inside_a_code_fence_is_not_a_heading() -> None:
    """代码块里的 # 是注释，不是标题 —— 边界必须钉死。"""
    body = (
        "# 真标题\n\n"
        + FENCE
        + "bash\n# 这是注释不是标题\necho hi\n"
        + FENCE
        + "\n\n正文\n"
    )
    hs = parse_headings(body)
    assert [h.title for h in hs] == ["真标题"]


def test_a_hash_without_a_space_is_not_a_heading() -> None:
    """#tag 是标签，不是标题。"""
    hs = parse_headings("#tag 不是标题\n\n# 才是标题\n")
    assert [h.title for h in hs] == ["才是标题"]


def test_skipped_heading_levels_are_kept_as_is() -> None:
    """h1 直接跳到 h3 —— 不报错，按原样保留。"""
    body = "# 一级\n\n### 三级\n\n内容\n"
    hs = parse_headings(body)
    assert [h.level for h in hs] == [1, 3]


# --- S1 标题层级切 ---


def _s1(**kw) -> ChunkStrategy:
    base = dict(
        id="S1-heading",
        kind="heading",
        max_chars=600,
        overlap=0,
        keep_heading_path=True,
    )
    base.update(kw)
    return ChunkStrategy(**base)


def test_heading_chunks_carry_the_heading_path() -> None:
    chunks = chunk_by_strategy(_doc(SAMPLE), _s1())
    paths = {c.heading_path for c in chunks}
    assert ("制度标题", "第二章 病假") in paths
    assert ("制度标题", "第三章 补卡") in paths


def test_keep_heading_path_prefixes_the_text() -> None:
    """标题路径前置 —— 把标题里的词注入块正文，BM25 才命得中。"""
    chunks = chunk_by_strategy(_doc(SAMPLE), _s1())
    hit = [c for c in chunks if "第二章 病假" in c.heading_path]
    assert hit, chunks
    assert hit[0].text.startswith("[制度标题 > 第二章 病假]")
    # 标题里的词必须出现在块文本里
    assert "病假" in hit[0].text


def test_without_keep_heading_path_the_text_has_no_prefix() -> None:
    chunks = chunk_by_strategy(_doc(SAMPLE), _s1(keep_heading_path=False))
    assert not any(c.text.startswith("[") for c in chunks)


def test_the_h1_section_does_not_swallow_the_h2_sections() -> None:
    """**这是一个真 bug 的回归测试。**

    原来 h1 的范围是「到下一个同级标题之前」，
    于是 h1 块吞掉了后面所有 h2 章节，标题路径也全错。
    正确规则：下一个标题（不论层级）之前的内容才属于当前标题。
    """
    chunks = chunk_by_strategy(_doc(SAMPLE), _s1())
    for c in chunks:
        # 第三章的内容不能在第二章的块里
        if c.heading_path and c.heading_path[-1] == "第二章 病假":
            assert "补卡" not in c.text


# --- S2 表格行切 ---


def _s2(**kw) -> ChunkStrategy:
    base = dict(
        id="S2-table",
        kind="table",
        max_chars=400,
        overlap=0,
        keep_heading_path=True,
        header_with_rows=True,
    )
    base.update(kw)
    return ChunkStrategy(**base)


def test_table_rows_are_never_split() -> None:
    """表格行不被劈开 —— 每行独立成块。"""
    chunks = chunk_by_strategy(_doc(SAMPLE), _s2())
    rows = [c for c in chunks if "0.5 天" in c.text]
    assert rows, [c.text for c in chunks]
    for c in rows:
        # 一个块里只能有一行数据（表头除外）
        assert "连续 2 天及以上需证明材料" not in c.text or (
            "连续 3 天及以上需部门负责人加签" not in c.text
        )


def test_the_table_header_travels_with_each_row() -> None:
    """表头随行 —— 否则单行丢了列名，检索不到「病假」这个词。"""
    chunks = chunk_by_strategy(_doc(SAMPLE), _s2())
    row = next(c for c in chunks if "连续 2 天及以上需证明材料" in c.text)
    assert "| 类型 | 最小申请单位 | 备注 |" in row.text
    assert "病假" in row.text


def test_without_the_header_only_rows_lose_the_column_names() -> None:
    chunks = chunk_by_strategy(_doc(SAMPLE), _s2(header_with_rows=False))
    row = next(c for c in chunks if "连续 2 天及以上需证明材料" in c.text)
    assert "最小申请单位" not in row.text


# --- S3 条款切 ---


def _s3(**kw) -> ChunkStrategy:
    base = dict(
        id="S3-article",
        kind="article",
        max_chars=500,
        overlap=0,
        keep_heading_path=True,
        pattern=r"第\s*[0-9一二三四五六七八九十百]+\s*条",
    )
    base.update(kw)
    return ChunkStrategy(**base)


def test_the_same_article_is_not_split() -> None:
    """同一条款不被劈开。"""
    body = (
        "## 规定\n\n"
        "第八条 差旅报销需要在出差结束后三十个工作日内提交。\n\n"
        "第九条 超期的须附说明。\n"
    )
    chunks = chunk_by_strategy(_doc(body), _s3())
    texts = [c.text for c in chunks]
    assert any("第八条" in t and "第九条" not in t for t in texts)
    assert any("第九条" in t for t in texts)


def test_an_invalid_article_pattern_is_rejected() -> None:
    with pytest.raises(ValueError):
        chunk_by_strategy(_doc(SAMPLE), _s3(pattern="(unclosed"))


def test_a_document_without_articles_falls_back_to_heading() -> None:
    chunks = chunk_by_strategy(_doc(SAMPLE), _s3())
    assert chunks


# --- 排除章节（语料清洗） ---


def test_excluded_headings_are_dropped() -> None:
    """「代表任务」是演示元内容，不是制度条款 —— 剔除它。"""
    body = (
        SAMPLE
        + "\n## 代表任务\n\n| 变体 | 任务示例 |\n|---|---|\n"
        + "| 可回答 | 请病假连续两天需要什么材料？ |\n"
    )
    with_meta = chunk_by_strategy(_doc(body), _s1())
    assert any("代表任务" in c.text for c in with_meta)
    without = chunk_by_strategy(_doc(body), _s1(exclude_headings=("代表任务",)))
    assert not any("代表任务" in c.text for c in without)


# --- 配置与向后兼容 ---


def test_the_shipped_config_loads() -> None:
    cfg = load_chunking_config()
    assert cfg.version == 1
    assert cfg.default_strategy in cfg.strategies
    for sid in ("S0-paragraph", "S1-heading", "S2-table", "S3-article", "S4-semantic"):
        assert sid in cfg.strategies, sid


def test_the_semantic_strategy_is_disabled_by_default() -> None:
    """S4 默认关闭 —— 这是有依据的取舍，不是没做。"""
    cfg = load_chunking_config()
    assert cfg.get("S4-semantic").enabled is False
    assert "S4-semantic" not in cfg.enabled_ids()


def test_the_default_strategy_is_heading_aware() -> None:
    cfg = load_chunking_config()
    assert cfg.default.kind == "heading"
    assert cfg.default.keep_heading_path is True


def test_the_old_call_signature_still_works() -> None:
    """旧调用方 chunk_document(doc) 行为不变 —— 600 基线不炸。"""
    chunks = chunk_document(_doc(SAMPLE))
    assert chunks
    assert all(not c.text.startswith("[") for c in chunks)
    assert all(c.strategy_id == "S0-paragraph" for c in chunks)


def test_max_chars_has_only_one_definition_in_the_source() -> None:
    """**max_chars 全局只有一处定义。**

    原来 answer.py 写 360、splitters.py 写 400 ——
    两处不一致意味着「改了参数没生效」或「生效了但不是你改的那个」。
    现在唯一的来源是 assets/chunking/strategies-v1.yaml。
    """
    offenders: list[str] = []
    for py in (BACKEND_SRC / "aiyykf").rglob("*.py"):
        if py.name == "chunking_config.py":
            continue
        text = py.read_text(encoding="utf-8")
        for m in re.finditer(r"max_chars\s*[:=]\s*(\d+)", text):
            line_start = text.rfind("\n", 0, m.start()) + 1
            line_end = text.find("\n", m.start())
            if line_end < 0:
                line_end = len(text)
            line = text[line_start:line_end]
            # 允许函数签名的默认值（那是「不传就用配置」）
            if "def " in line or "-> " in line:
                continue
            offenders.append(f"{py.relative_to(BACKEND_SRC)}: {line.strip()}")
    assert not offenders, offenders


def test_the_corpus_chunks_with_the_default_strategy() -> None:
    """真实语料用默认策略能切出块，且每块都带标题路径。"""
    cfg = load_chunking_config()
    docs = load_corpus(corpus_dir())
    chunks = []
    for d in docs:
        chunks.extend(chunk_by_strategy(d, cfg.default))
    assert len(chunks) > 20
    assert all(c.strategy_id == cfg.default_strategy for c in chunks)



def test_a_personal_question_is_routed_before_the_relevance_gate() -> None:
    """**顺序回归测试。**

    「我的年假还剩几天」在制度库里本来就检索不到 ——
    如果先判相关性，就会误报成 no_answer，
    而不是「这要去人事系统查」。

    「是不是个人问题」是**路由**判断，
    「检索到的内容相不相关」是**相关性**判断 ——
    路由必须在前。
    """
    from aiyykf.knowledge.answer import answer_policy_question
    from aiyykf.core.assets import corpus_dir

    r = answer_policy_question("我的年假还剩几天？", corpus_dir())
    assert r["mode"] == "needs_clarification"
    assert "人事" in r["answer"] or "假勤" in r["answer"]


def test_an_out_of_scope_question_still_refuses() -> None:
    """移动相关性问题之后，拒答逻辑没有被破坏。"""
    from aiyykf.knowledge.answer import answer_policy_question
    from aiyykf.core.assets import corpus_dir

    r = answer_policy_question("明天广州天气怎么样？", corpus_dir())
    assert r["mode"] == "no_answer"
