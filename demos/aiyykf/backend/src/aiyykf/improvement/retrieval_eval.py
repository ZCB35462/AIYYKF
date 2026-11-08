"""T50: 检索层评测 runner —— 让"切分/召回/排序"三件事各自可归因。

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
from ..knowledge.splitters import Chunk, chunk_document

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


def load_retrieval_cases(eval_dir: Path | str, filename: str = "rag_dev_cases.json") -> list[RetrievalCase]:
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
) -> list[Chunk]:
    """按当前切片参数建块池。"""
    chunks: list[Chunk] = []
    for doc in load_corpus(corpus_dir):
        chunks.extend(
            chunk_document(doc, max_chars=max_chars, overlap=overlap)
        )
    return chunks


def run_retrieval_eval(
    *,
    corpus_dir: Path | str,
    cases: Sequence[RetrievalCase],
    profile: RetrievalProfile = PROFILE_E2,
    k: int = 5,
    max_chars: int = 400,
    overlap: int = 40,
    strategy: str = "paragraph-v1",
) -> RetrievalEvalReport:
    """跑一轮检索层评测。

    默认 E2（RRF 融合）；换 profile 就能对比召回/排序的影响。
    """
    chunks = build_chunks(
        corpus_dir, max_chars=max_chars, overlap=overlap, strategy=strategy
    )
    by_doc: dict[str, list[RankedChunk]] = {}
    for i, c in enumerate(chunks):
        by_doc.setdefault(c.doc_id, []).append(
            RankedChunk(chunk_id=c.chunk_id, doc_id=c.doc_id, text=c.text, rank=i + 1)
        )

    report = RetrievalEvalReport(
        suite_id="rag-retrieval-v1",
        profile_id=profile.profile_id,
        embedding_profile=profile.embedding_profile,
        rerank_profile=profile.rerank_profile,
        chunking=ChunkingFingerprint(
            strategy=strategy, max_chars=max_chars, overlap=overlap
        ),
        k=k,
    )

    for case in cases:
        if case.expect_reject:
            # 拒答类用例：检索层不评分，但要记下来（防止把它们当高分）
            report.notes.append(f"{case.case_id}: expect_reject — not scored at retrieval layer")
            continue
        hits = hybrid_retrieve(case.question, chunks, profile, k=k)
        ranked = [
            RankedChunk(
                chunk_id=h.chunk_id, doc_id=h.doc_id, text=h.text, rank=i + 1
            )
            for i, h in enumerate(hits)
        ]
        doc_pool: list[RankedChunk] = []
        for c in chunks:
            doc_pool.append(
                RankedChunk(
                    chunk_id=c.chunk_id, doc_id=c.doc_id, text=c.text, rank=0
                )
            )
        s = score_case(case, ranked, k=k, all_chunks=doc_pool)
        report.scores.append(s)
        report.per_case.append(
            {
                "case_id": case.case_id,
                "question": case.question,
                "hit": s.hit,
                "recall": s.recall,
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
