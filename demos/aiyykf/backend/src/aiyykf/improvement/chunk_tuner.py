"""T52: 切片参数网格扫描 runner。

**为什么要有这个**

原来 E2 35/36 是手工重跑记在 `eval/revisions.md` 里的 ——
不可复现、不可对比、也不���保证没挑数字。

现在一条命令跑完整张网格，输出**全部行**，包括更差的行。

**规矩已经在 `eval/revisions.md` 里立过**：
E0 36/36 与 E2 35/36 并列记录，不择优。
**这套评测体系最值钱的地方，就是它证明你的数字不是挑出来的。**

"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Sequence

from ..knowledge.chunking_config import load_chunking_config
from ..knowledge.corpus import load_corpus
from ..knowledge.pipeline import PROFILE_E0, PROFILE_E2, RetrievalProfile, hybrid_retrieve
from ..knowledge.splitters import ChunkStrategy, chunk_by_strategy
from .retrieval_metrics import RankedChunk, RetrievalCase, aggregate, score_case


@dataclass(frozen=True)
class GridPoint:
    """网格上的一个点 —— 一次切片配置。"""

    strategy_id: str
    max_chars: int
    overlap: int
    keep_heading_path: bool = True
    exclude_headings: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return (
            f"{self.strategy_id}/max_chars={self.max_chars}"
            f"/overlap={self.overlap}"
            f"/path={int(self.keep_heading_path)}"
        )

    def to_strategy(self, base: ChunkStrategy) -> ChunkStrategy:
        return replace(
            base,
            max_chars=self.max_chars,
            overlap=self.overlap,
            keep_heading_path=self.keep_heading_path,
            exclude_headings=self.exclude_headings or base.exclude_headings,
        )


@dataclass(frozen=True)
class GridRow:
    """一行的实测结果。"""

    label: str
    strategy_id: str
    max_chars: int
    overlap: int
    keep_heading_path: bool
    chunks: int
    hit_rate: float
    recall: float
    mrr: float
    ndcg: float
    fragmentation: float
    cases: int
    k: int = 5
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "strategy_id": self.strategy_id,
            "max_chars": self.max_chars,
            "overlap": self.overlap,
            "keep_heading_path": self.keep_heading_path,
            "chunks": self.chunks,
            # **键名里的 @N 是真跑的 top_k** —— 见 retrieval_tuner.RetrievalRow。
            "top_k": self.k,
            f"hit_rate@{self.k}": round(self.hit_rate, 4),
            f"recall@{self.k}": round(self.recall, 4),
            f"mrr@{self.k}": round(self.mrr, 4),
            f"ndcg@{self.k}": round(self.ndcg, 4),
            "chunk_fragmentation_rate": round(self.fragmentation, 4),
            "cases": self.cases,
            "notes": list(self.notes),
        }


DEFAULT_GRID: tuple[GridPoint, ...] = (
    # 策略对比（每个策略的代表参数）
    GridPoint("S0-paragraph", 400, 40, keep_heading_path=False),
    GridPoint("S1-heading", 400, 0),
    GridPoint("S1-heading", 600, 0),
    GridPoint("S1-heading", 600, 80),
    GridPoint("S2-table", 400, 0),
    GridPoint("S3-article", 500, 0),
    # max_chars 扫描
    GridPoint("S1-heading", 300, 0),
    GridPoint("S1-heading", 240, 0),
    GridPoint("S1-heading", 200, 30),
    GridPoint("S1-heading", 160, 20),
    GridPoint("S1-heading", 120, 20),
    # **负向实验**：关掉标题路径前置
    GridPoint("S1-heading", 600, 0, keep_heading_path=False),
    GridPoint("S0-paragraph", 400, 40, keep_heading_path=False),
)


def _evaluate_point(
    point: GridPoint,
    base: ChunkStrategy,
    cases: Sequence[RetrievalCase],
    docs: Sequence[Any],
    profile: RetrievalProfile,
    k: int,
) -> GridRow:
    strategy = point.to_strategy(base)
    chunks: list[Any] = []
    for doc in docs:
        chunks.extend(chunk_by_strategy(doc, strategy))
    pool = [
        RankedChunk(chunk_id=c.chunk_id, doc_id=c.doc_id, text=c.text, rank=0)
        for c in chunks
    ]
    scores = []
    for case in cases:
        if case.expect_reject:
            continue
        hits = hybrid_retrieve(case.question, chunks, profile, k=k)
        ranked = [
            RankedChunk(
                chunk_id=h.chunk_id,
                doc_id=h.doc_id,
                text=h.text,
                rank=i + 1,
            )
            for i, h in enumerate(hits)
        ]
        scores.append(score_case(case, ranked, k=k, all_chunks=pool))
    agg = aggregate(scores)
    notes: list[str] = []
    if not strategy.exclude_headings:
        notes.append("含演示元内容（代表任务）")
    else:
        notes.append("已剔除演示元内容")
    return GridRow(
        label=point.label,
        strategy_id=point.strategy_id,
        max_chars=point.max_chars,
        overlap=point.overlap,
        keep_heading_path=point.keep_heading_path,
        chunks=len(chunks),
        hit_rate=float(agg["hit_rate@k"]),
        recall=float(agg["recall@k"]),
        mrr=float(agg["mrr@k"]),
        ndcg=float(agg["ndcg@k"]),
        fragmentation=float(agg["chunk_fragmentation_rate"]),
        cases=len(scores),
        k=k,
        notes=notes,
    )


def run_grid(
    *,
    cases: Sequence[RetrievalCase],
    corpus_dir: Path | str,
    grid: Iterable[GridPoint] = DEFAULT_GRID,
    profile: RetrievalProfile = PROFILE_E2,
    k: int = 5,
) -> list[GridRow]:
    """跑完整张网格。**返回全部行 —— 包括更差的行。**

    刻意不做「只保留最优」：
    一张只有最优行的表证明不了任何东西。
    """
    cfg = load_chunking_config()
    docs = load_corpus(corpus_dir)
    rows: list[GridRow] = []
    for point in grid:
        base = cfg.get(point.strategy_id)
        rows.append(_evaluate_point(point, base, cases, docs, profile, k))
    return rows


def grid_to_markdown(
    rows: Sequence[GridRow],
    *,
    profile: RetrievalProfile = PROFILE_E2,
    k: int = 5,
) -> str:
    """出 Markdown 对比表。**全部行都保留。**"""
    lines: list[str] = []
    lines.append("| 切片配置 | 块数 | Recall@%d | MRR@%d | nDCG@%d | 碎片率 | 备注 |" % (k, k, k))
    lines.append("|---|---|---|---|---|---|---|")
    for r in rows:
        lines.append(
            "| `%s` | %d | %.4f | %.4f | %.4f | %.4f | %s |"
            % (
                r.label,
                r.chunks,
                r.recall,
                r.mrr,
                r.ndcg,
                r.fragmentation,
                "; ".join(r.notes),
            )
        )
    lines.append("")
    lines.append(f"profile: `{profile.profile_id}`　k={k}")
    return "\n".join(lines)


def run_heading_path_probe(
    *,
    corpus_dir: Path | str,
    eval_dir: Path | str,
    strategy_id: str = "S1-heading",
    profile: RetrievalProfile = PROFILE_E0,
    k: int = 5,
    filename: str = "rag_heading_path_cases.json",
) -> dict[str, Any]:
    """**负向实验**：把 keep_heading_path 关掉重跑一遍。

    **为什么主评测集测不出来**：
    主评测集（rag_dev_cases.json）的 27 条查询，关键词**大部分在正文里**，
    所以标题路径前置只微调分数、不改变金标块的排名 ——
    22/27 条的 top-10 顺序变了，但金标名次一次都没变。

    **这不是"标题路径没用"，是"这个评测集对它不敏感"。**
    所以要专门造一套查询词**只出现在标题里**的用例，
    才能把这个变量的因果效应测出来。

    返回前后对照的完整指标。
    """
    from .retrieval_eval import load_retrieval_cases

    cases = load_retrieval_cases(Path(eval_dir), filename=filename)
    cfg = load_chunking_config()
    base = cfg.get(strategy_id)
    docs = load_corpus(corpus_dir)
    out: dict[str, Any] = {"strategy_id": strategy_id, "k": k, "cases": len(cases)}
    for keep in (True, False):
        strategy = replace(base, keep_heading_path=keep)
        chunks: list[Any] = []
        for doc in docs:
            chunks.extend(chunk_by_strategy(doc, strategy))
        pool = [
            RankedChunk(chunk_id=c.chunk_id, doc_id=c.doc_id, text=c.text, rank=0)
            for c in chunks
        ]
        scores = []
        for case in cases:
            if case.expect_reject:
                continue
            hits = hybrid_retrieve(case.question, chunks, profile, k=k)
            ranked = [
                RankedChunk(
                    chunk_id=h.chunk_id,
                    doc_id=h.doc_id,
                    text=h.text,
                    rank=i + 1,
                )
                for i, h in enumerate(hits)
            ]
            scores.append(score_case(case, ranked, k=k, all_chunks=pool))
        agg = aggregate(scores)
        out[f"keep_heading_path={keep}"] = {
            "chunks": len(chunks),
            "hit_rate@k": round(float(agg["hit_rate@k"]), 4),
            "recall@k": round(float(agg["recall@k"]), 4),
            "mrr@k": round(float(agg["mrr@k"]), 4),
            "ndcg@k": round(float(agg["ndcg@k"]), 4),
            "per_case": [
                {"case_id": s.case_id, "hit": s.hit, "recall": round(s.recall, 4),
                 "reciprocal_rank": round(s.reciprocal_rank, 4)}
                for s in scores
            ],
        }
    return out


def write_report(
    rows: Sequence[GridRow],
    path: Path | str,
    *,
    profile: RetrievalProfile = PROFILE_E2,
    k: int = 5,
    extra: dict[str, Any] | None = None,
) -> None:
    """写 JSON 原始数据 + Markdown 对比表。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "profile_id": profile.profile_id,
        "embedding_profile": profile.embedding_profile,
        "rerank_profile": profile.rerank_profile,
        "k": k,
        "rows": [r.as_dict() for r in rows],
    }
    if extra:
        doc.update(extra)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
