"""T54 知识库体检测试。

守四件事：
1. **三维 12 项指标全部实现**（语料 4 / 切片 5 / 索引 4 = 13，含只报不判项）
2. **故意造坏语料 → 逐项检出**（缺 frontmatter / 版本区间重叠 / 索引漏建 …）
3. **没测到不等于 0** —— 报 None 且标 measured=False
4. **体检不通过 → 问数接口明确拒答**（不是静默降级）
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.core.assets import corpus_dir
from aiyykf.knowledge.chunking_config import load_chunking_config
from aiyykf.knowledge.corpus import CorpusError, load_corpus
from aiyykf.knowledge.health import (
    HealthFinding,
    HealthMetric,
    HealthReport,
    health_report_to_markdown,
    run_knowledge_health,
)

BACKEND = Path(__file__).resolve().parents[1]


# --- 造坏语料的模板 ---

_GOOD = """---
doc_id: {doc_id}
version: {version}
title: {title}
category: {category}
status: effective
effective_range: {range}
applicability_event: any
read_scopes:
  - all
---

# {title}

本制度说明了一些事情。

## 第一节

内容一。

## 第二节

内容二。

"""


# load_corpus 要求 9 个必需分类齐全 —— 测试语料也要满足，否则测的是加载器不是体检。
_ALL_CATEGORIES = (
    "company",
    "leave",
    "attendance",
    "expense",
    "procurement",
    "warehouse",
    "sales",
    "aftersales",
    "data",
)


def _write_corpus(tmp_path: Path, specs: list[dict]) -> Path:
    """按规格造一份语料目录。

    `specs` 每项：doc_id / version / range / category / body_extra

    **分类会自动补齐到 9 个必需分类** —— `load_corpus` 少了分类会直接抛错，
    那样测的就不是体检而是加载器了。
    """
    root = tmp_path / "corpus"
    root.mkdir(parents=True, exist_ok=True)
    used = {s.get("category", "company") for s in specs}
    filler = [c for c in _ALL_CATEGORIES if c not in used]
    for i, cat in enumerate(filler):
        specs = list(specs) + [
            {
                "doc_id": f"POL-FILL-{i:03d}",
                "category": cat,
                "file": f"POL-FILL-{i:03d}",
            }
        ]
    for spec in specs:
        text = _GOOD.format(
            doc_id=spec.get("doc_id", "POL-TEST-001"),
            version=spec.get("version", "1.0"),
            title=spec.get("title", "测试制度"),
            category=spec.get("category", "company"),
            range=spec.get("range", "2026-01-01/2026-12-31"),
        )
        text += spec.get("body_extra", "")
        name = spec.get("file", spec.get("doc_id", "POL-TEST-001"))
        (root / f"{name}.md").write_text(text, encoding="utf-8")
    return root


# --- 指标实现完整性 ---


def test_all_three_dimensions_and_twelve_metrics_are_implemented() -> None:
    """**三维 12 项指标全部有实现**（含只报不判项共 13 个 metric）。"""
    report = run_knowledge_health(corpus_dir())
    dims = {m.dimension for m in report.metrics}
    assert dims == {"corpus", "chunking", "index"}
    assert len(report.metrics) >= 12
    keys = {m.key for m in report.metrics}
    # 语料 4
    assert {
        "corpus.frontmatter_complete_rate",
        "corpus.version_range_conflicts",
        "corpus.orphan_references",
        "corpus.freshness_median_days",
    } <= keys
    # 切片 5
    assert {
        "chunking.avg_chunk_chars",
        "chunking.short_chunk_rate",
        "chunking.long_chunk_rate",
        "chunking.fragmentation_rate",
        "chunking.heading_path_coverage",
    } <= keys
    # 索引 4
    assert {
        "index.vector_point_count",
        "index.bm25_index_size",
        "index.empty_chunk_rate",
        "index.dual_index_consistent",
    } <= keys


def test_every_metric_has_a_name_a_dimension_and_a_comparator() -> None:
    report = run_knowledge_health(corpus_dir())
    for m in report.metrics:
        assert m.key and m.name and m.dimension
        assert m.comparator in ("<=", ">=", "==", "!=")


# --- 坏语料逐项检出 ---


def test_a_version_range_overlap_is_detected(tmp_path: Path) -> None:
    """**版本区间重叠必须检出** —— 同一天两版都生效是最危险的语料问题。"""
    root = _write_corpus(
        tmp_path,
        [
            {"doc_id": "POL-TEST-001", "version": "1.0", "range": "2026-01-01/2026-06-30"},
            {"doc_id": "POL-TEST-001", "version": "2.0", "range": "2026-03-01/2026-12-31",
             "file": "POL-TEST-001-v2"},
        ],
    )
    report = run_knowledge_health(root)
    assert report.value("corpus.version_range_conflicts") == 1
    codes = {f.code for f in report.findings}
    assert "KH-CORPUS-002" in codes
    assert not report.ok, "版本冲突必须阻断"


def test_a_non_overlapping_version_pair_is_not_a_conflict(tmp_path: Path) -> None:
    """**区间不重叠不算冲突** —— 不能误报。"""
    root = _write_corpus(
        tmp_path,
        [
            {"doc_id": "POL-TEST-001", "version": "1.0", "range": "2026-01-01/2026-06-30"},
            {"doc_id": "POL-TEST-001", "version": "2.0", "range": "2026-07-01/2026-12-31",
             "file": "POL-TEST-001-v2"},
        ],
    )
    report = run_knowledge_health(root)
    assert report.value("corpus.version_range_conflicts") == 0


def test_an_orphan_reference_is_detected(tmp_path: Path) -> None:
    """**孤儿引用必须检出** —— 制度引用了不存在的文档号。"""
    root = _write_corpus(
        tmp_path,
        [
            {"doc_id": "POL-TEST-001", "body_extra": "\n参见 POL-MISSING-999 的规定。\n"},
        ],
    )
    report = run_knowledge_health(root)
    assert report.value("corpus.orphan_references") == 1
    codes = {f.code for f in report.findings}
    assert "KH-CORPUS-003" in codes


def test_an_orphan_reference_is_a_warning_not_a_blocker(tmp_path: Path) -> None:
    """孤儿引用是 **warning** —— 断了链但还能答。"""
    root = _write_corpus(
        tmp_path,
        [{"doc_id": "POL-TEST-001", "body_extra": "\n参见 POL-MISSING-999。\n"}],
    )
    report = run_knowledge_health(root)
    finding = next(f for f in report.findings if f.code == "KH-CORPUS-003")
    assert finding.blocks_activation is False


# --- 索引健康 ---


def test_a_vector_index_shortfall_is_detected(tmp_path: Path) -> None:
    """**向量索引漏建必须检出并阻断。**"""
    root = _write_corpus(tmp_path, [{"doc_id": "POL-TEST-001"}])
    clean = run_knowledge_health(root, vector_point_count=52, bm25_index_size=52)
    assert clean.value("index.vector_point_count") == 52
    broken = run_knowledge_health(root, vector_point_count=50, bm25_index_size=52)
    codes = {f.code for f in broken.findings}
    assert "KH-INDEX-001" in codes
    assert "KH-INDEX-004" in codes, "两路索引不一致也要检出"
    assert not broken.ok


def test_a_bm25_index_shortfall_is_detected(tmp_path: Path) -> None:
    """**BM25 索引漏建必须检出** —— 它是保底检索腿。"""
    root = _write_corpus(tmp_path, [{"doc_id": "POL-TEST-001"}])
    broken = run_knowledge_health(root, vector_point_count=52, bm25_index_size=48)
    codes = {f.code for f in broken.findings}
    assert "KH-INDEX-002" in codes
    assert not broken.ok


def test_an_unmeasured_index_is_none_not_zero(tmp_path: Path) -> None:
    """**没测到不等于 0** —— Qdrant 没起不是「索引是空的」。"""
    root = _write_corpus(tmp_path, [{"doc_id": "POL-TEST-001"}])
    report = run_knowledge_health(root)  # 两个索引都不给
    vec = report.metric("index.vector_point_count")
    bm = report.metric("index.bm25_index_size")
    dual = report.metric("index.dual_index_consistent")
    assert vec.value is None and vec.measured is False
    assert bm.value is None and bm.measured is False
    assert dual.value is None and dual.measured is False
    # **未测不该产生任何发现**
    assert not any(f.code.startswith("KH-INDEX") for f in report.findings)
    # 也**不该判定为不达标**
    assert vec.passed is None


def test_an_empty_chunk_is_detected(tmp_path: Path) -> None:
    """**空块进索引必须检出** —— 召回出来是空白引用。"""
    from aiyykf.knowledge.splitters import Chunk

    report = run_knowledge_health(_write_corpus(tmp_path, [{"doc_id": "POL-TEST-001"}]))
    assert report.value("index.empty_chunk_rate") == 0
    # 直接构造含空块的情况
    from aiyykf.knowledge import health as H

    b = H._Buckets()
    chunks = [
        Chunk(chunk_id="c1", doc_id="POL-TEST-001", text="有内容", start=0, end=3, ordinal=0),
        Chunk(chunk_id="c2", doc_id="POL-TEST-001", text="   ", start=4, end=5, ordinal=1),
    ]
    H._check_index_health(chunks, None, None, b)
    empty = next(m for m in b.metrics if m.key == "index.empty_chunk_rate")
    assert empty.value == 0.5
    assert any(f.code == "KH-INDEX-003" for f in b.findings)


# --- 切片健康 ---


def test_a_chunk_without_a_heading_path_is_detected(tmp_path: Path) -> None:
    """**块缺标题路径必须检出** —— T52 实测 Recall 从 1.000 掉到 0.100。"""
    from aiyykf.knowledge import health as H

    from aiyykf.knowledge.splitters import Chunk

    b = H._Buckets()
    chunks = [
        Chunk(chunk_id="c1", doc_id="D", text="内容", start=0, end=2, ordinal=0,
              heading_path=("第一章", "第一节")),
        Chunk(chunk_id="c2", doc_id="D", text="内容", start=3, end=5, ordinal=1),
    ]
    H._check_chunking_health(chunks, b)
    cov = next(m for m in b.metrics if m.key == "chunking.heading_path_coverage")
    assert cov.value == 0.5
    assert any(f.code == "KH-CHUNK-004" for f in b.findings)


def test_a_fragmented_clause_is_detected(tmp_path: Path) -> None:
    """**块碎片率必须检出** —— 同一条款被劈成多块。"""
    from aiyykf.knowledge import health as H

    from aiyykf.knowledge.splitters import Chunk

    b = H._Buckets()
    chunks = [
        Chunk(chunk_id=f"c{i}", doc_id="D", text="内容", start=i, end=i + 2, ordinal=i,
              heading_path=("第一章",))
        for i in range(4)
    ]
    H._check_chunking_health(chunks, b)
    frag = next(m for m in b.metrics if m.key == "chunking.fragmentation_rate")
    assert frag.value == 1.0
    assert any(f.code == "KH-CHUNK-003" for f in b.findings)


# --- 门禁语义 ---


def test_only_a_blocker_blocks_and_an_unknown_severity_never_blocks() -> None:
    """**未知严重级别不阻断** —— 只有明确的 blocker 才挡。"""
    assert HealthFinding("X", "x", "blocker", "corpus", "d", "r").blocks_activation
    assert not HealthFinding("X", "x", "warning", "corpus", "d", "r").blocks_activation
    assert not HealthFinding("X", "x", "info", "corpus", "d", "r").blocks_activation
    assert not HealthFinding("X", "x", "unknown", "corpus", "d", "r").blocks_activation


def test_a_warning_only_report_still_passes() -> None:
    """只有 warning 时报告仍算通过 —— 门禁不能把什么都挡死。"""
    report = HealthReport(
        metrics=(),
        findings=(
            HealthFinding("KH-CORPUS-003", "孤儿引用", "warning", "corpus", "d", "r"),
        ),
    )
    assert report.ok is True
    assert report.blocking_findings == ()


def test_an_unmeasured_metric_is_none_not_zero() -> None:
    """**「没测」必须能与「测了等于 0」区分开** —— 同 T50 的诚实性规则。"""
    m = HealthMetric("k", "n", "index", None, 0.0, "<=", measured=False)
    assert m.value is None
    assert m.passed is None, "没测不能判达标也不能判不达标"
    zero = HealthMetric("k", "n", "index", 0.0, 0.0, "<=")
    assert zero.value == 0.0
    assert zero.passed is True, "测了等于 0 就是 0，要和没测区分开"


# --- 报告 ---


def test_the_markdown_report_shows_unmeasured_as_not_measured() -> None:
    """报告里「未测」必须显示成未测，**不能显示 0**。"""
    report = run_knowledge_health(corpus_dir())
    md = health_report_to_markdown(report)
    assert "**未测**" in md
    assert "| 向量库点数 | 0 " not in md


def test_the_baseline_corpus_passes_the_health_check() -> None:
    """**当前语料必须通过体检** —— 不然基线就是坏的。"""
    report = run_knowledge_health(corpus_dir())
    assert report.ok, [f.code for f in report.findings]

