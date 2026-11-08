"""T50/T17: 检索层评测 runner —— 让"切分/召回/排序"三件事各自可归因。

**和端到端评测的区别**

端到端评测说"这条回答对了没有"。检索层评测说：

- 正确的**文档**进了 top-k 吗        -> 召回问题
- 正确的**块**进了 top-k 吗          -> 召回 + 切分问题
- 正确的块排前面了吗                 -> 排序问题
- 正确条款被切碎了吗                 -> **切分策略问题**

这四个问题指向四个完全不同的优化动作。分不开，就只能"换个 embedding 试试"。

**诚实性规则**（沿用 eval_suites.py 的规矩）

- 没标 gold_chunks 的用例**不计入块级指标分母** —— 不能拿 0 充数
- 拒答类用例（expect_reject）单独计数，**不算高分**
- 报告必须带 embedding_profile / rerank_profile / **切片参数指纹**
  —— 换了策略不写清楚，等于混着报数字
- **没测的指标报 None，不报 0** —— 同一条规矩

**切片策略必须和生产一致（T17 修）**

原实现的 `run_retrieval_eval` 默认用 `chunk_document` 的段落定长切（400 字 / 40 字重叠），
而**生产链路用的是 `chunk_by_strategy(cfg.default)`（S1-heading 策略）**。

后果：同一份题集，评测报出来的数和线上跑出来的数**不是一回事**，
而报告里看不出差别 —— 这比没有报告更坏。

现在默认切片策略**跟着生产走**（读 `chunking/strategies-v1.yaml`），
只有显式传 `strategy_id=None` + `max_chars` 才退回旧的段落切。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from ..knowledge.corpus import load_corpus
from ..knowledge.pipeline import (
    PROFILE_E0,
    PROFILE_E2,
    PROFILE_E3,
    RetrievalProfile,
    hybrid_retrieve,
)
from ..knowledge.splitters import Chunk, chunk_by_strategy, chunk_document

from .retrieval_metrics import (
    GoldChunk,
    RankedChunk,
    RetrievalCase,
    RetrievalScores,
    aggregate,
    score_case,
)


@dataclass(frozen=True)
class ChunkingFingerprint:
    """切片参数指纹 —— 报告里必须写清楚，否则换了策略就分不清了。"""

    strategy: str
    max_chars: int
    overlap: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "max_chars": self.max_chars,
            "overlap": self.overlap,
        }

    def fingerprint(self) -> str:
        return f"{self.strategy}/max_chars={self.max_chars}/overlap={self.overlap}"


@dataclass
class RetrievalEvalReport:
    """一份检索层评测报告。"""

    suite_id: str
    profile_id: str
    embedding_profile: str | None
    rerank_profile: str | None
    chunking: ChunkingFingerprint
    k: int
    scores: list[RetrievalScores] = field(default_factory=list)
    per_case: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        agg = aggregate(self.scores)
        return {
            "suite_id": self.suite_id,
            "profile_id": self.profile_id,
            "embedding_profile": self.embedding_profile,
            "rerank_profile": self.rerank_profile,
            "chunking": self.chunking.as_dict(),
            "chunking_fingerprint": self.chunking.fingerprint(),
            "k": self.k,
            "metrics": agg,
            "per_case": self.per_case,
            "notes": self.notes + agg.get("notes", []),
        }


def load_retrieval_cases(
    eval_dir: Path | str, filename: str = "rag_dev_cases.json"
) -> list[RetrievalCase]:
    """读取带块级标注的检索层评测集。"""
    path = Path(eval_dir) / filename
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases: list[RetrievalCase] = []
    for c in raw.get("cases", []):
        golds = tuple(
            GoldChunk(
                doc_id=g["doc_id"],
                must_include=tuple(g.get("must_include", ())),
                rationale=g.get("rationale", ""),
                chunk_id=g.get("chunk_id"),
                anchor_heading=g.get("anchor_heading", ""),
                source_start=g.get("source_start"),
                source_end=g.get("source_end"),
                version=g.get("version", ""),
            )
            for g in c.get("gold_chunks", ())
        )
        cases.append(
            RetrievalCase(
                case_id=c["case_id"],
                question=c["question"],
                expected_doc_id=c.get("expected_doc_id"),
                gold_chunks=golds,
                acceptable_doc_ids=tuple(c.get("acceptable_doc_ids", ())),
                expect_reject=bool(c.get("expect_reject", False)),
                task_type=c.get("task_type", ""),
                tags=tuple(c.get("tags", ())),
            )
        )
    return cases


def build_chunks(
    corpus_dir: Path | str,
    *,
    max_chars: int = 400,
    overlap: int = 40,
    strategy: str = "paragraph-v1",
    strategy_id: str | None = None,
) -> list[Chunk]:
    """按切片参数建块池。

    **默认走生产策略**（`strategy_id=None` 时读 `strategies-v1.yaml` 的默认项）。
    显式传 `max_chars` 且 `strategy_id=None` 时退回旧的段落切 ——
    那是**显式选择**，不是默认行为。
    """
    if strategy_id is None and strategy == "paragraph-v1" and (
        max_chars != 400 or overlap != 40
    ):
        # 显式给了段落参数 -> 用段落切
        chunks: list[Chunk] = []
        for doc in load_corpus(corpus_dir):
            chunks.extend(
                chunk_document(doc, max_chars=max_chars, overlap=overlap)
            )
        return chunks
    if strategy_id is None:
        from ..knowledge.chunking_config import load_chunking_config

        cfg = load_chunking_config()
        base = cfg.default
        strategy_id = base.id
        max_chars = base.max_chars
        overlap = base.overlap
        chunks = []
        for doc in load_corpus(corpus_dir):
            chunks.extend(chunk_by_strategy(doc, base))
        return chunks
    from ..knowledge.chunking_config import load_chunking_config

    cfg = load_chunking_config()
    base = cfg.get(strategy_id)
    chunks = []
    for doc in load_corpus(corpus_dir):
        chunks.extend(chunk_by_strategy(doc, base))
    return chunks


def _fingerprint_for(
    *, strategy_id: str | None, max_chars: int, overlap: int, strategy: str
) -> ChunkingFingerprint:
    if strategy_id is None:
        from ..knowledge.chunking_config import load_chunking_config

        base = load_chunking_config().default
        return ChunkingFingerprint(
            strategy=base.id, max_chars=base.max_chars, overlap=base.overlap
        )
    return ChunkingFingerprint(
        strategy=strategy_id, max_chars=max_chars, overlap=overlap
    )


def run_retrieval_eval(
    *,
    corpus_dir: Path | str,
    cases: Sequence[RetrievalCase],
    profile: RetrievalProfile = PROFILE_E2,
    k: int = 5,
    max_chars: int | None = None,
    overlap: int | None = None,
    strategy: str = "paragraph-v1",
    strategy_id: str | None = None,
) -> RetrievalEvalReport:
    """跑一轮检索层评测。

    默认 E2（RRF 融合）；换 profile 就能对比召回/排序的影响。
    **默认切片策略跟生产一致**（见 `build_chunks`）。
    """
    from ..knowledge.chunking_config import load_chunking_config

    if strategy_id is None:
        base = load_chunking_config().default
        eff_max = base.max_chars if max_chars is None else max_chars
        eff_overlap = base.overlap if overlap is None else overlap
        eff_strategy_id = base.id
    else:
        base = load_chunking_config().get(strategy_id)
        eff_max = base.max_chars if max_chars is None else max_chars
        eff_overlap = base.overlap if overlap is None else overlap
        eff_strategy_id = strategy_id

    if strategy_id is None and strategy != "paragraph-v1":
        eff_strategy_id = strategy

    if eff_strategy_id == "paragraph-v1":
        chunks = build_chunks(
            corpus_dir, max_chars=eff_max, overlap=eff_overlap, strategy="paragraph-v1"
        )
    else:
        from ..knowledge.chunking_config import load_chunking_config as _lcc

        cfg = _lcc()
        cfg_strategy = cfg.get(eff_strategy_id)
        from dataclasses import replace as _replace

        cfg_strategy = _replace(
            cfg_strategy, max_chars=eff_max, overlap=eff_overlap
        )
        chunks = []
        for doc in load_corpus(corpus_dir):
            chunks.extend(chunk_by_strategy(doc, cfg_strategy))

    by_doc: dict[str, list[RankedChunk]] = {}
    doc_pool: list[RankedChunk] = []
    for c in chunks:
        doc_pool.append(
            RankedChunk(
                chunk_id=c.chunk_id,
                doc_id=c.doc_id,
                text=c.text,
                rank=0,
                start=c.start,
                end=c.end,
            )
        )

    report = RetrievalEvalReport(
        suite_id="rag-retrieval-v1",
        profile_id=profile.profile_id,
        embedding_profile=profile.embedding_profile,
        rerank_profile=profile.rerank_profile,
        chunking=ChunkingFingerprint(
            strategy=eff_strategy_id,
            max_chars=eff_max,
            overlap=eff_overlap,
        ),
        k=k,
    )

    for case in cases:
        if case.expect_reject:
            # 拒答类用例：检索层不评分，但要记下来（防止把它们当高分）
            report.notes.append(
                f"{case.case_id}: expect_reject — not scored at retrieval layer"
            )
            continue
        hits = hybrid_retrieve(case.question, chunks, profile, k=k)
        # **区间必须来自被检索的那块本身** —— hybrid_retrieve 返回的是
        # RetrievedChunk，没有区间；这里按 chunk_id 回查，避免错位。
        by_id = {c.chunk_id: c for c in chunks}
        ranked = [
            RankedChunk(
                chunk_id=h.chunk_id,
                doc_id=h.doc_id,
                text=h.text,
                rank=i + 1,
                start=by_id[h.chunk_id].start if h.chunk_id in by_id else None,
                end=by_id[h.chunk_id].end if h.chunk_id in by_id else None,
            )
            for i, h in enumerate(hits)
        ]
        s = score_case(case, ranked, k=k, all_chunks=doc_pool)
        report.scores.append(s)
        report.per_case.append(
            {
                "case_id": case.case_id,
                "question": case.question,
                "hit": s.hit,
                "recall": s.recall,
                "anchor_recall": s.anchor_recall,
                "precision": s.precision,
                "rr": s.reciprocal_rank,
                "ndcg": s.ndcg,
                "fragmentation": s.fragmentation,
                "retrieved": [
                    {"chunk_id": r.chunk_id, "doc_id": r.doc_id, "rank": r.rank}
                    for r in ranked
                ],
            }
        )
    return report
