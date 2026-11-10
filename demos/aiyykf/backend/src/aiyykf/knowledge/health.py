"""T54: 知识库体检 —— 语料 / 切片 / 索引 三维巡检。

**为什么要有这个模块**

端到端问答评测是**滞后指标** —— 语料脏了、切分坏了、索引漏建了，
端到端分数会掉，但**掉到多少才被察觉，取决于运气**。

体检是**领先指标** —— 它直接检查资产本身，
不依赖问答是否碰巧问到了坏的那块。

**这跟数仓的数据质量巡检是同一件事**，只是对象从表换成了文档：

| 数仓 | 知识库 |
|---|---|
| 表字段非空率 | frontmatter 完整率 |
| 分区区间重叠 | 版本生效区间冲突 |
| 外键孤儿引用 | 制度引用了不存在的文档号 |
| 血缘对账（上下游行数一致） | 双索引块数一致（BM25 vs 向量） |
| 数据质量门禁阻断发布 | 体检不过 → 问答拒答 |

**三条硬规则**（同 09-T42 的门禁语义）：

1. **没测不等于 0** —— 测不到的项报 `None`，不报 0。
2. **未知严重级别不阻断** —— 只有明确的 blocker 才挡。
3. **阻断必须说清是哪条** —— 返回规则编号 + 理由，不是一句"体检不通过"。

"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Sequence

from .chunking_config import load_chunking_config
from .corpus import DocumentMeta, load_corpus, parse_frontmatter
from .splitters import Chunk, chunk_by_strategy


# --- 严重级别（与 09-T42 的门禁语义一致） ---
SEVERITY_BLOCKER = "blocker"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"


@dataclass(frozen=True)
class HealthFinding:
    """一条体检发现。

    **必须能指到具体规则** —— 只说"体检不通过"没有可操作性。
    """

    code: str
    name: str
    severity: str
    dimension: str
    detail: str
    rationale: str

    @property
    def blocks_activation(self) -> bool:
        """**只有明确的 blocker 才阻断** —— 未知严重级别不阻断。"""
        return self.severity == SEVERITY_BLOCKER

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "severity": self.severity,
            "dimension": self.dimension,
            "detail": self.detail,
            "rationale": self.rationale,
            "blocks_activation": self.blocks_activation,
        }


@dataclass(frozen=True)
class HealthMetric:
    """一项体检指标。

    `value` 允许为 None —— **没测到不等于 0**。
    """

    key: str
    name: str
    dimension: str
    value: float | None
    threshold: float | None
    comparator: str          # "<=" | ">=" | "==" | "!="
    unit: str = ""
    measured: bool = True
    note: str = ""

    @property
    def passed(self) -> bool | None:
        """达标与否。**没测到返回 None**，不返回 True 也不返回 False。"""
        if not self.measured or self.value is None or self.threshold is None:
            return None
        if self.comparator == "<=":
            return self.value <= self.threshold
        if self.comparator == ">=":
            return self.value >= self.threshold
        if self.comparator == "==":
            return abs(self.value - self.threshold) < 1e-9
        if self.comparator == "!=":
            return abs(self.value - self.threshold) >= 1e-9
        raise ValueError(f"unknown comparator: {self.comparator}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "dimension": self.dimension,
            "value": self.value,
            "threshold": self.threshold,
            "comparator": self.comparator,
            "unit": self.unit,
            "measured": self.measured,
            "passed": self.passed,
            "note": self.note,
        }


@dataclass(frozen=True)
class HealthReport:
    """体检报告。"""

    metrics: tuple[HealthMetric, ...]
    findings: tuple[HealthFinding, ...]
    checked_at: str = ""

    @property
    def ok(self) -> bool:
        """**没有 blocker 级发现才算通过** —— warning 不阻断。"""
        return not any(f.blocks_activation for f in self.findings)

    @property
    def blocking_findings(self) -> tuple[HealthFinding, ...]:
        return tuple(f for f in self.findings if f.blocks_activation)

    def metric(self, key: str) -> HealthMetric | None:
        for m in self.metrics:
            if m.key == key:
                return m
        return None

    def value(self, key: str) -> float | None:
        m = self.metric(key)
        return m.value if m else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checked_at": self.checked_at,
            "metrics": [m.as_dict() for m in self.metrics],
            "findings": [f.as_dict() for f in self.findings],
            "blocking_codes": [f.code for f in self.blocking_findings],
            "severity_counts": self.severity_counts(),
        }

    def severity_counts(self) -> dict[str, int]:
        counts = {SEVERITY_BLOCKER: 0, SEVERITY_WARNING: 0, SEVERITY_INFO: 0}
        for f in self.findings:
            counts[f.severity] = counts.get(f.severity, 0) + 1
        return counts


@dataclass
class _Buckets:
    """收集器 —— 让每个检查函数只管产出，不关心汇总。"""

    metrics: list[HealthMetric] = field(default_factory=list)
    findings: list[HealthFinding] = field(default_factory=list)

    def metric(self, m: HealthMetric) -> None:
        self.metrics.append(m)

    def finding(self, f: HealthFinding) -> None:
        self.findings.append(f)



# ---------------------------------------------------------------- 语料健康


def _check_corpus_health(
    docs: Sequence[DocumentMeta],
    corpus_dir: Path,
    b: _Buckets,
    raw_stats: dict | None = None,
) -> None:
    """**维度 1：语料健康** —— 4 项。

    1. frontmatter 完整率
    2. 版本区间重叠冲突数
    3. 孤儿引用数
    4. 语料新鲜度（中位生效区间距今天数）
    """
    from .versions import parse_effective_range

    # --- 1. frontmatter 完整率 ---
    # 口径用**磁盘上的原始文件数**，不是成功解析出来的文档数 ——
    # 否则「坏文件被跳过」会让完整率虚高到 100%。
    if raw_stats:
        total = int(raw_stats.get("total_files", len(docs)))
        complete = int(raw_stats.get("complete_files", len(docs)))
    else:
        total = len(docs)
        complete = len(docs)
    missing_docs = [
        d.source_path for d in docs
        if not all(
            getattr(d, name, None)
            for name in ("doc_id", "version", "effective_range")
        )
    ]
    rate = (complete / total) if total else None
    b.metric(
        HealthMetric(
            key="corpus.frontmatter_complete_rate",
            name="frontmatter 完整率",
            dimension="corpus",
            value=rate,
            threshold=1.0,
            comparator=">=",
            unit="ratio",
            note=f"{complete}/{total} 篇文档 doc_id/version/effective_range 齐全",
        )
    )
    if rate is not None and rate < 1.0:
        b.finding(
            HealthFinding(
                code="KH-CORPUS-001",
                name="frontmatter 不完整",
                severity=SEVERITY_BLOCKER,
                dimension="corpus",
                detail=f"{len(missing_docs)} 篇文档缺 doc_id/version/effective_range: "
                + ", ".join(missing_docs[:5]),
                rationale="缺版本元数据的文档无法参与版本生效解析，"
                "答出来的引用无法说明依据哪一版制度。",
            )
        )

    # --- 2. 版本区间重叠冲突数 ---
    by_doc: dict[str, list[DocumentMeta]] = {}
    for doc in docs:
        by_doc.setdefault(doc.doc_id, []).append(doc)
    conflicts: list[str] = []
    for doc_id, group in by_doc.items():
        if len(group) < 2:
            continue
        ranges = []
        for d in group:
            try:
                ranges.append((d, parse_effective_range(d.effective_range)))
            except Exception:
                continue
        for i in range(len(ranges)):
            for j in range(i + 1, len(ranges)):
                (da, ra), (db, rb) = ranges[i], ranges[j]
                if ra.start and rb.end and ra.start > rb.end:
                    continue
                if rb.start and ra.end and rb.start > ra.end:
                    continue
                conflicts.append(
                    f"{doc_id}: v{da.version}({ra.raw}) 与 v{db.version}({rb.raw}) 区间重叠"
                )
    b.metric(
        HealthMetric(
            key="corpus.version_range_conflicts",
            name="版本区间重叠冲突数",
            dimension="corpus",
            value=float(len(conflicts)),
            threshold=0.0,
            comparator="<=",
            unit="count",
            note="; ".join(conflicts[:3]) if conflicts else "无重叠",
        )
    )
    if conflicts:
        b.finding(
            HealthFinding(
                code="KH-CORPUS-002",
                name="版本生效区间冲突",
                severity=SEVERITY_BLOCKER,
                dimension="corpus",
                detail="; ".join(conflicts[:5]),
                rationale="同一制度的两个版本在同一天都生效，"
                "resolve_applicable 会同时返回两者 —— "
                "答出来的版本结论不可信，调用方无法判断该用哪一版。",
            )
        )

    # --- 3. 孤儿引用 ---
    known_ids = {d.doc_id for d in docs}
    orphans: list[str] = []
    import re as _re

    ref_re = _re.compile(r"POL-[A-Z]+-\d+")
    for doc in docs:
        for ref in sorted(set(ref_re.findall(doc.body))):
            if ref not in known_ids:
                orphans.append(f"{doc.doc_id} → {ref}")
    b.metric(
        HealthMetric(
            key="corpus.orphan_references",
            name="孤儿引用数",
            dimension="corpus",
            value=float(len(orphans)),
            threshold=0.0,
            comparator="<=",
            unit="count",
            note="; ".join(orphans[:5]) if orphans else "无孤儿引用",
        )
    )
    if orphans:
        b.finding(
            HealthFinding(
                code="KH-CORPUS-003",
                name="孤儿引用",
                severity=SEVERITY_WARNING,
                dimension="corpus",
                detail="; ".join(orphans[:5]),
                rationale="制度里引用了不存在的文档号 —— "
                "读者按引用去查会找不到，链条断了。",
            )
        )

    # --- 4. 语料新鲜度 ---
    # 口径：**这一版已经生效多少天**（从生效区间起点算）。
    # 不用「距区间终点的天数」—— 多数制度生效区间是开到年底的，
    # 那样算出来永远是 0，新鲜度指标就废了。
    today = date.today()
    ages: list[int] = []
    for doc in docs:
        try:
            r = parse_effective_range(doc.effective_range)
        except Exception:
            continue
        anchor = r.start
        if anchor is None:
            ages.append(0)
            continue
        ages.append(max((today - anchor).days, 0))
    ages_sorted = sorted(ages)
    median_age = float(ages_sorted[len(ages_sorted) // 2]) if ages_sorted else None
    b.metric(
        HealthMetric(
            key="corpus.freshness_median_days",
            name="语料新鲜度（中位生效距今天数）",
            dimension="corpus",
            value=median_age,
            threshold=None,
            comparator=">=",
            unit="days",
            note="越接近 0 越新；本项**只报不判** —— 新鲜度没有普适阈值",
        )
    )

# ---------------------------------------------------------------- 切片健康


def _check_chunking_health(chunks: Sequence[Chunk], b: _Buckets) -> None:
    """**维度 2：切片健康** —— 4 项。

    1. 平均块长度
    2. 过短块率（<50 字）
    3. 过长块率（>800 字）
    4. 块碎片率（同一条款被切成多块）
    5. 标题路径覆盖率
    """
    total = len(chunks)
    if not total:
        b.metric(
            HealthMetric(
                key="chunking.avg_chunk_chars",
                name="平均块长度",
                dimension="chunking",
                value=None,
                threshold=None,
                comparator=">=",
                unit="chars",
                measured=False,
                note="没有块 —— **测不到不等于 0**",
            )
        )
        for key, name, thr, comp, unit in (
            ("chunking.short_chunk_rate", "过短块率", 0.10, "<=", "ratio"),
            ("chunking.long_chunk_rate", "过长块率", 0.10, "<=", "ratio"),
            ("chunking.fragmentation_rate", "块碎片率", 0.15, "<=", "ratio"),
            ("chunking.heading_path_coverage", "标题路径覆盖率", 1.0, ">=", "ratio"),
        ):
            b.metric(
                HealthMetric(
                    key=key,
                    name=name,
                    dimension="chunking",
                    value=None,
                    threshold=thr,
                    comparator=comp,
                    unit=unit,
                    measured=False,
                    note="没有块 —— **测不到不等于 0**",
                )
            )
        return

    lengths = [len(c.text) for c in chunks]
    avg_len = sum(lengths) / total
    b.metric(
        HealthMetric(
            key="chunking.avg_chunk_chars",
            name="平均块长度",
            dimension="chunking",
            value=avg_len,
            threshold=None,
            comparator=">=",
            unit="chars",
            note=f"{total} 块；本项**只报不判** —— 合理长度随策略而变",
        )
    )

    short_rate = sum(1 for n in lengths if n < 50) / total
    b.metric(
        HealthMetric(
            key="chunking.short_chunk_rate",
            name="过短块率（<50 字）",
            dimension="chunking",
            value=short_rate,
            threshold=0.10,
            comparator="<=",
            unit="ratio",
            note=f"{sum(1 for n in lengths if n < 50)}/{total} 块过短",
        )
    )
    if short_rate > 0.10:
        b.finding(
            HealthFinding(
                code="KH-CHUNK-001",
                name="块过短",
                severity=SEVERITY_WARNING,
                dimension="chunking",
                detail=f"{short_rate:.1%} 的块短于 50 字（{sum(1 for n in lengths if n < 50)}/{total}）",
                rationale="过短的块信息量不足，BM25 命中的信号被稀释，"
                "而且引用出来读者也看不懂。",
            )
        )

    long_rate = sum(1 for n in lengths if n > 800) / total
    b.metric(
        HealthMetric(
            key="chunking.long_chunk_rate",
            name="过长块率（>800 字）",
            dimension="chunking",
            value=long_rate,
            threshold=0.10,
            comparator="<=",
            unit="ratio",
            note=f"{sum(1 for n in lengths if n > 800)}/{total} 块过长",
        )
    )
    if long_rate > 0.10:
        b.finding(
            HealthFinding(
                code="KH-CHUNK-002",
                name="块过长",
                severity=SEVERITY_WARNING,
                dimension="chunking",
                detail=f"{long_rate:.1%} 的块长于 800 字（{sum(1 for n in lengths if n > 800)}/{total}）",
                rationale="过长的块会让 BM25 的长度归一化失准，"
                "且引用出来定位不到具体条款。",
            )
        )

    # --- 块碎片率 ---
    # 同一个标题路径下被切成多块的比例 —— 说明条款被劈开了
    by_path: dict[tuple[str, ...], int] = {}
    for c in chunks:
        key = (c.doc_id,) + tuple(c.heading_path)
        by_path[key] = by_path.get(key, 0) + 1
    fragmented = sum(1 for v in by_path.values() if v > 1)
    frag_rate = fragmented / len(by_path) if by_path else None
    b.metric(
        HealthMetric(
            key="chunking.fragmentation_rate",
            name="块碎片率",
            dimension="chunking",
            value=frag_rate,
            threshold=0.15,
            comparator="<=",
            unit="ratio",
            note=f"{fragmented}/{len(by_path)} 个标题路径被切成多块",
        )
    )
    if frag_rate is not None and frag_rate > 0.15:
        b.finding(
            HealthFinding(
                code="KH-CHUNK-003",
                name="块碎片率偏高",
                severity=SEVERITY_WARNING,
                dimension="chunking",
                detail=f"{frag_rate:.1%} 的标题路径被切成多块（{fragmented}/{len(by_path)}）",
                rationale="同一条款被劈成多块会把答案稀释，"
                "召回的块只带半句话 —— 引用出来读者接不上上下文。",
            )
        )

    # --- 标题路径覆盖率 ---
    with_path = sum(1 for c in chunks if c.heading_path)
    coverage = with_path / total
    b.metric(
        HealthMetric(
            key="chunking.heading_path_coverage",
            name="标题路径覆盖率",
            dimension="chunking",
            value=coverage,
            threshold=1.0,
            comparator=">=",
            unit="ratio",
            note=f"{with_path}/{total} 块带上了标题路径",
        )
    )
    if coverage < 1.0:
        b.finding(
            HealthFinding(
                code="KH-CHUNK-004",
                name="块缺标题路径",
                severity=SEVERITY_WARNING,
                dimension="chunking",
                detail=f"{(total - with_path)}/{total} 块没有标题路径",
                rationale="没带标题路径的块，引用出来读者不知道是哪一章哪一条；"
                "T52 实测：关掉标题路径前置，Recall@5 从 1.000 掉到 0.100。",
            )
        )

# ---------------------------------------------------------------- 索引健康


def _check_index_health(
    chunks: Sequence[Chunk],
    vector_point_count: int | None,
    bm25_index_size: int | None,
    b: _Buckets,
) -> None:
    """**维度 3：索引健康** —— 4 项。

    1. 向量库点数 == 块总数
    2. BM25 索引块数 == 块总数
    3. 空块率
    4. 两路索引块数一致

    **向量库测不到时报 None，不报 0** —— Qdrant 没起不是「索引是空的」。
    """
    total = len(chunks)

    # --- 1. 向量库点数 ---
    b.metric(
        HealthMetric(
            key="index.vector_point_count",
            name="向量库点数",
            dimension="index",
            value=(float(vector_point_count) if vector_point_count is not None else None),
            threshold=float(total) if total else None,
            comparator="==",
            unit="count",
            measured=vector_point_count is not None,
            note=("Qdrant 未接入 —— **测不到不等于 0**" if vector_point_count is None
                  else f"{vector_point_count} 个点 vs {total} 块"),
        )
    )
    if vector_point_count is not None and total and vector_point_count != total:
        # H5：区分「索引缺失」与「索引陈旧」，并给可操作重建指引。
        if vector_point_count == 0:
            case = "索引缺失"
        elif vector_point_count < total:
            case = "索引陈旧（点数少于块数）"
        else:
            case = "索引陈旧（存在旧包残留点）"
        b.finding(
            HealthFinding(
                code="KH-INDEX-001",
                name=f"向量索引{case}",
                severity=SEVERITY_BLOCKER,
                dimension="index",
                detail=(
                    f"{case}：向量库 {vector_point_count} 个点，切片产出 {total} 块。"
                    "知识包已切换或索引陈旧，请重建索引："
                    "POST /api/admin/knowledge/reindex，或重启服务触发启动自愈"
                ),
                rationale="索引点数与块数不等 —— dense 检索腿会漏召回，"
                "而且这种漏是**静默**的：答出来的内容看着正常，只是少了一块。",
            )
        )

    # --- 2. BM25 索引块数 ---
    b.metric(
        HealthMetric(
            key="index.bm25_index_size",
            name="BM25 索引块数",
            dimension="index",
            value=(float(bm25_index_size) if bm25_index_size is not None else None),
            threshold=float(total) if total else None,
            comparator="==",
            unit="count",
            measured=bm25_index_size is not None,
            note=("未建 BM25 索引 —— **测不到不等于 0**" if bm25_index_size is None
                  else f"{bm25_index_size} 条 vs {total} 块"),
        )
    )
    if bm25_index_size is not None and total and bm25_index_size != total:
        b.finding(
            HealthFinding(
                code="KH-INDEX-002",
                name="BM25 索引漏建",
                severity=SEVERITY_BLOCKER,
                dimension="index",
                detail=f"BM25 索引 {bm25_index_size} 条，切片产出 {total} 块",
                rationale="BM25 是保底检索腿 —— 它漏了，"
                "整条召回链路就少了一条腿，且没有任何报错。",
            )
        )

    # --- 3. 空块率 ---
    empty = sum(1 for c in chunks if not c.text.strip())
    empty_rate = empty / total if total else None
    b.metric(
        HealthMetric(
            key="index.empty_chunk_rate",
            name="空块率",
            dimension="index",
            value=empty_rate,
            threshold=0.0,
            comparator="<=",
            unit="ratio",
            note=f"{empty}/{total} 块为空白",
        )
    )
    if empty:
        b.finding(
            HealthFinding(
                code="KH-INDEX-003",
                name="空块进入索引",
                severity=SEVERITY_BLOCKER,
                dimension="index",
                detail=f"{empty} 个空白块",
                rationale="空块进了索引 —— 召回时会被当成有内容的块返回，"
                "引用出来是空白，读者看到的是幻觉一样的空引用。",
            )
        )

    # --- 4. 两路索引一致 ---
    if vector_point_count is not None and bm25_index_size is not None:
        consistent = vector_point_count == bm25_index_size
        b.metric(
            HealthMetric(
                key="index.dual_index_consistent",
                name="两路索引块数一致",
                dimension="index",
                value=(1.0 if consistent else 0.0),
                threshold=1.0,
                comparator=">=",
                unit="bool",
                note=f"向量 {vector_point_count} vs BM25 {bm25_index_size}",
            )
        )
        if not consistent:
            b.finding(
                HealthFinding(
                    code="KH-INDEX-004",
                    name="两路索引不一致",
                    severity=SEVERITY_BLOCKER,
                    dimension="index",
                    detail=f"向量库 {vector_point_count} 点 vs BM25 {bm25_index_size} 条",
                    rationale="两路索引对不齐 —— 这是**血缘对账**："
                    "同一个切片产物灌进了两个索引，对不上说明有一路没灌全。",
                )
            )
    else:
        b.metric(
            HealthMetric(
                key="index.dual_index_consistent",
                name="两路索引块数一致",
                dimension="index",
                value=None,
                threshold=1.0,
                comparator=">=",
                unit="bool",
                measured=False,
                note="至少一路索引不可用 —— **测不到不等于 0**",
            )
        )


# ---------------------------------------------------------------- 主入口


def run_knowledge_health(
    corpus_dir: Path | str,
    *,
    vector_point_count: int | None = None,
    bm25_index_size: int | None = None,
    strategy_id: str | None = None,
    checked_at: str = "",
) -> HealthReport:
    """跑一次完整体检。

    **三个维度：语料 / 切片 / 索引。**

    `vector_point_count` / `bm25_index_size` 传 None 表示**没测** ——
    报告里报 None 并标 `measured=False`，**不报 0**。
    """
    root = Path(corpus_dir)
    docs, raw_findings, raw_stats = _scan_raw_corpus(root)
    cfg = load_chunking_config()
    strategy = cfg.default
    if strategy_id:
        strategy = cfg.get(strategy_id)
    chunks: list[Chunk] = []
    for doc in docs:
        chunks.extend(chunk_by_strategy(doc, strategy))

    b = _Buckets()
    for f in raw_findings:
        b.finding(f)
    _check_corpus_health(docs, root, b, raw_stats)
    _check_chunking_health(chunks, b)
    _check_index_health(chunks, vector_point_count, bm25_index_size, b)

    return HealthReport(
        metrics=tuple(b.metrics),
        findings=tuple(b.findings),
        checked_at=checked_at or date.today().isoformat(),
    )


def health_report_to_markdown(report: HealthReport) -> str:
    """体检报告 → Markdown。**未测项显示「未测」而不是 0。**"""
    lines: list[str] = []
    lines.append("# 知识库体检报告")
    lines.append("")
    lines.append(f"- 检查日期：{report.checked_at}")
    lines.append(f"- 总体结论：**{'通过' if report.ok else '不通过'}**")
    lines.append("")
    for dim, title in (
        ("corpus", "语料健康"),
        ("chunking", "切片健康"),
        ("index", "索引健康"),
    ):
        lines.append(f"## {title}")
        lines.append("")
        lines.append("| 指标 | 实测 | 阈值 | 结论 |")
        lines.append("|---|---|---|---|")
        for m in report.metrics:
            if m.dimension != dim:
                continue
            if not m.measured or m.value is None:
                shown = "**未测**"
                verdict = "—"
            elif m.threshold is None:
                # 本项**只报不判** —— 没有普适阈值的指标不判达标/不达标
                shown = f"{m.value:g} {m.unit}".strip()
                verdict = "只报不判"
            else:
                shown = f"{m.value:g} {m.unit}".strip()
                verdict = "达标" if m.passed else "**不达标**"
            thr = "—" if m.threshold is None else f"{m.comparator} {m.threshold:g}"
            lines.append(f"| {m.name} | {shown} | {thr} | {verdict} |")
        lines.append("")
    if report.findings:
        lines.append("## 发现")
        lines.append("")
        lines.append("| 编号 | 名称 | 级别 | 维度 | 说明 |")
        lines.append("|---|---|---|---|---|")
        for f in report.findings:
            lines.append(
                f"| {f.code} | {f.name} | {f.severity} | {f.dimension} | {f.detail} |"
            )
        lines.append("")
    else:
        lines.append("**没有发现任何问题。**")
        lines.append("")
    return "\n".join(lines)

# ---------------------------------------------------------------- 原始扫描


def _scan_raw_corpus(root: Path) -> tuple[list[DocumentMeta], list[HealthFinding], dict]:
    """**体检读的是磁盘上的原始文件，不是 load_corpus 的产物。**

    这一点很关键：

    `load_corpus` 遇到第一个问题就抛 `CorpusError` ——
    **语料坏了，体检本身就跑不动**，那体检就没有意义了。

    所以这里自己扫：能解析的解析，解析不了的**记成一条发现**。
    **体检的职责是把坏的地方指出来，不是自己先崩掉。**

    另外 `load_corpus` 强制 `doc_id` 唯一 ——
    所以「同一制度两个版本区间重叠」这种冲突**在正常加载路径下不可能存在**。
    体检走原始扫描才检得出来（这本身说明：
    **真正的冲突源是磁盘上的文件，不是加载后的对象**）。
    """
    findings = []
    docs = []
    stats = {"total_files": 0, "complete_files": 0}
    if not root.is_dir():
        findings.append(
            HealthFinding(
                code="KH-CORPUS-000",
                name="语料目录不存在",
                severity=SEVERITY_BLOCKER,
                dimension="corpus",
                detail=f"目录不存在：{root}",
                rationale="语料目录都没有 —— 问答直接没有依据。",
            )
        )
        return docs, findings, stats
    paths = sorted(root.rglob("*.md"))
    if not paths:
        findings.append(
            HealthFinding(
                code="KH-CORPUS-000",
                name="语料目录为空",
                severity=SEVERITY_BLOCKER,
                dimension="corpus",
                detail=f"{root} 下没有任何 .md",
                rationale="没有文档 —— 问答没有任何依据。",
            )
        )
        return docs, findings, stats
    stats["total_files"] = len(paths)
    for path in paths:
        text = path.read_text(encoding="utf-8")
        try:
            meta, body = parse_frontmatter(text, source=str(path))
        except Exception as exc:
            findings.append(
                HealthFinding(
                    code="KH-CORPUS-001",
                    name="frontmatter 不可解析",
                    severity=SEVERITY_BLOCKER,
                    dimension="corpus",
                    detail=f"{path.name}: {exc}",
                    rationale="frontmatter 解析不了的文档既进不了版本解析，"
                    "也进不了切片 —— 它是一块死数据。",
                )
            )
            continue
        missing = [
            f for f in ("doc_id", "version", "effective_range") if not meta.get(f)
        ]
        if missing:
            findings.append(
                HealthFinding(
                    code="KH-CORPUS-001",
                    name="frontmatter 不完整",
                    severity=SEVERITY_BLOCKER,
                    dimension="corpus",
                    detail=f"{path.name}: 缺 {', '.join(missing)}",
                    rationale="缺版本元数据的文档无法参与版本生效解析，"
                    "答出来的引用无法说明依据哪一版制度。",
                )
            )
            continue
        scopes = meta.get("read_scopes") or []
        if isinstance(scopes, str):
            scopes = [scopes]
        docs.append(
            DocumentMeta(
                doc_id=str(meta["doc_id"]),
                version=str(meta["version"]),
                title=str(meta.get("title") or meta["doc_id"]),
                category=str(meta.get("category") or "unknown"),
                status=str(meta.get("status") or "unknown"),
                effective_range=str(meta["effective_range"]),
                applicability_event=str(meta.get("applicability_event") or "any"),
                read_scopes=tuple(str(s) for s in scopes) or ("all",),
                content_hash="",
                source_path=str(path),
                body=body,
                transition_rule=str(meta.get("transition_rule") or ""),
            )
        )
    stats["complete_files"] = len(docs)
    return docs, findings, stats

