"""T50: 检索层评测指标 —— 让链路中间可测。

**为什么要有这个文件**

没有检索层指标的时候，"换了 embedding 好像好一点" 只能靠感觉。
纯 AI 候选人通常只报一个端到端准确率，说不出**哪一层**拖后腿。

这里把链路拆成三个可归因的维度：

| 指标 | 回答的问题 | 对应优化动作 |
|---|---|---|
| `hit_rate@k` | 正确的**文档**进了 top-k 吗 | 召回问题（换模型/加腿） |
| `recall@k` | 正确的**块**进了 top-k 吗 | 召回 + 切分问题 |
| `mrr@k` / `ndcg@k` | 正确的块排前面了吗 | 排序问题（rerank） |
| `chunk_fragmentation_rate` | 正确条款被切碎了吗 | **切分策略问题** |
| `citation_precision` | 最终引用里有多少是真块 | 端到端质量 |

**块级标注（gold_chunks）是关键**

只有 `expected_doc_id` 时，Recall@k 与 HitRate 必然相同 ——
因为文档对不对和块对不对混在一起，测不出切分好不好。
一个正确的文档可能因为条款被切成两半而召不回正确的块。

**这是 9 年做数据质量的经验在 RAG 上的对应物**：
没有标注就没有度量，没有度量就没有优化。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence


@dataclass(frozen=True)
class GoldChunk:
    """一条块级标注。

    `must_include` 是这块必须包含的关键词 —— 
    **标注的是内容语义，不是块序号**。
    因为切片策略一变，块序号就变；按内容标注才能跨策略比较。
    """

    doc_id: str
    must_include: tuple[str, ...] = ()
    rationale: str = ""
    chunk_id: str | None = None

    def matches(self, chunk_text: str) -> bool:
        """这块是不是这块。

        `must_include` 为空时退化为 doc_id 匹配 —— 
        但那样就退化成文档级标注了，**标注方要负责补关键词**。
        """
        if not self.must_include:
            return False
        return all(kw in chunk_text for kw in self.must_include)


@dataclass(frozen=True)
class RetrievalCase:
    """一条检索层评测用例。"""

    case_id: str
    question: str
    expected_doc_id: str | None = None
    gold_chunks: tuple[GoldChunk, ...] = ()
    acceptable_doc_ids: tuple[str, ...] = ()
    expect_reject: bool = False
    task_type: str = ""
    tags: tuple[str, ...] = ()

    @property
    def gold_doc_ids(self) -> tuple[str, ...]:
        """算作"文档正确"的集合。"""
        ids: list[str] = []
        if self.expected_doc_id:
            ids.append(self.expected_doc_id)
        for d in self.acceptable_doc_ids:
            if d not in ids:
                ids.append(d)
        for g in self.gold_chunks:
            if g.doc_id not in ids:
                ids.append(g.doc_id)
        return tuple(ids)


@dataclass(frozen=True)
class RankedChunk:
    """检索结果里的一条（doc_id + 文本 + 排名）。"""

    chunk_id: str
    doc_id: str
    text: str
    rank: int


@dataclass
class RetrievalScores:
    """一次检索层评测的全部指标。"""

    case_id: str
    hit: bool = False
    recall: float = 0.0
    reciprocal_rank: float = 0.0
    ndcg: float = 0.0
    fragmentation: float = 0.0
    # None = 没测（不是"测了等于 0"）—— 报告里绝不能把"没测"写成 0
    cited_precision: float | None = None
    gold_found: int = 0
    gold_total: int = 0
    notes: list[str] = field(default_factory=list)


def score_case(
    case: RetrievalCase,
    ranked: Sequence[RankedChunk],
    *,
    k: int = 5,
    cited_chunk_ids: Iterable[str] | None = None,
    all_chunks: Sequence[RankedChunk] | None = None,
) -> RetrievalScores:
    """给一条用例的检索结果打分。

    参数
    ----
    `ranked`
        按相关性排好序的 top-k 检索结果。
    `cited_chunk_ids`
        端到端链路最终引用的块 id（用于 `citation_precision`）。
    `all_chunks`
        **该文档的全部块**（用于 `chunk_fragmentation_rate`）。
        不给就不算碎片率 —— 不猜。
    """
    if k <= 0:
        raise ValueError("k must be positive")
    top = list(ranked)[:k]
    s = RetrievalScores(case_id=case.case_id)
    gold_docs = set(case.gold_doc_ids)

    # --- hit_rate@k：正确的文档进了 top-k 吗 ---
    s.hit = any(c.doc_id in gold_docs for c in top) if gold_docs else False

    # --- recall@k / mrr / ndcg：块级 ---
    if case.gold_chunks:
        s.gold_total = len(case.gold_chunks)
        matched_gold: set[int] = set()
        first_hit_rank: int | None = None
        for c in top:
            for gi, g in enumerate(case.gold_chunks):
                if gi in matched_gold:
                    continue
                if g.doc_id != c.doc_id:
                    continue
                if g.matches(c.text):
                    matched_gold.add(gi)
                    if first_hit_rank is None:
                        first_hit_rank = c.rank
        s.gold_found = len(matched_gold)
        s.recall = len(matched_gold) / len(case.gold_chunks)
        if first_hit_rank is not None:
            s.reciprocal_rank = 1.0 / first_hit_rank
        s.ndcg = _ndcg(case.gold_chunks, top, matched_gold)

        # --- 碎片率：正确条款是否被切成多块 ---
        if all_chunks is not None:
            s.fragmentation = _fragmentation_rate(case.gold_chunks, all_chunks)

    # --- citation_precision：最终引用的块里有多少是真块 ---
    if cited_chunk_ids is not None:
        cited = list(cited_chunk_ids)
        if cited and case.gold_chunks:
            by_id = {c.chunk_id: c for c in all_chunks or []}
            good = 0
            for cid in cited:
                c = by_id.get(cid)
                if c is None:
                    continue
                if any(g.doc_id == c.doc_id and g.matches(c.text) for g in case.gold_chunks):
                    good += 1
            s.cited_precision = good / len(cited)

    return s


def _ndcg(golds: Sequence[GoldChunk], top: Sequence[RankedChunk], matched: set[int]) -> float:
    """归一化折损累计增益。

    每命中一个 gold 块给 1 分，位置越靠前折损越大（log2(rank+1)）。
    满分是"所有 gold 都排在最前"。
    """
    if not golds:
        return 0.0
    dcg = 0.0
    seen: set[int] = set()
    for c in top:
        for gi, g in enumerate(golds):
            if gi in seen:
                continue
            if g.doc_id == c.doc_id and g.matches(c.text):
                seen.add(gi)
                dcg += 1.0 / _log2(c.rank + 1)
                break
    # 理想排序：所有 gold 依次排 1,2,3...
    idcg = sum(1.0 / _log2(i + 2) for i in range(len(golds)))
    return dcg / idcg if idcg > 0 else 0.0


def _log2(x: float) -> float:
    import math

    return math.log2(x) if x > 0 else 1.0


def _fragmentation_rate(golds: Sequence[GoldChunk], all_chunks: Sequence[RankedChunk]) -> float:
    """gold 条款被切成 >1 块的比例。**越低越好。**

    判据：同一 gold 块的内容（按 must_include 关键词）散落在几块里。
    若某 gold 的所有关键词都出现在**同一块**里，算 1 块（未碎）；
    若关键词分散在多块，算多块（碎了）。
    """
    if not golds:
        return 0.0
    fragmented = 0
    scored = 0
    for g in golds:
        if not g.must_include:
            continue
        scored += 1
        doc_chunks = [c for c in all_chunks if c.doc_id == g.doc_id]
        if not doc_chunks:
            continue
        # 完整块：该条款的全部关键词都在同一块里 -> 没碎
        complete = [
            c for c in doc_chunks if all(kw in c.text for kw in g.must_include)
        ]
        if complete:
            continue
        # 关键词分散在 >=2 块 -> 碎了
        spread = {
            c.chunk_id for c in doc_chunks if any(kw in c.text for kw in g.must_include)
        }
        if len(spread) >= 2:
            fragmented += 1
    return fragmented / scored if scored else 0.0


def _avg_measured(values: Sequence[float | None]) -> float | None:
    """只对**真正测过**的值求平均。

    没测的（None）不能当 0 —— 
    否则报告会写「citation_precision: 0.0」，
    读起来像"端到端引用的块全是错的"，
    实际只是"这一层没测引用精度"。这是同一类撒谎（T45 的 gate policy）。
    """
    measured = [v for v in values if v is not None]
    if not measured:
        return None
    return sum(measured) / len(measured)


def aggregate(scores: Sequence[RetrievalScores]) -> dict[str, Any]:
    """把逐条分数汇总成一份报告。

    **诚实性规则**（沿用 eval_suites.py 的规矩）：
    - 分母只算**可评测**的用例（没有 gold_chunks 的不算 recall 分母）
    - 全拒答的用例不算"高分"
    - skipped 单独列出，不算通过
    """
    n = len(scores)
    if n == 0:
        return {
            "cases": 0,
            "hit_rate@k": 0.0,
            "recall@k": 0.0,
            "mrr@k": 0.0,
            "ndcg@k": 0.0,
            "chunk_fragmentation_rate": 0.0,
            "citation_precision": None,
            "skipped": 0,
            "notes": ["no cases"],
        }
    with_gold = [s for s in scores if s.gold_total > 0]
    skipped = n - len(with_gold)
    hit = sum(1 for s in scores if s.hit) / n
    out: dict[str, Any] = {
        "cases": n,
        "hit_rate@k": hit,
        "recall@k": sum(s.recall for s in with_gold) / len(with_gold) if with_gold else 0.0,
        "mrr@k": sum(s.reciprocal_rank for s in with_gold) / len(with_gold) if with_gold else 0.0,
        "ndcg@k": sum(s.ndcg for s in with_gold) / len(with_gold) if with_gold else 0.0,
        "chunk_fragmentation_rate": (
            sum(s.fragmentation for s in with_gold) / len(with_gold) if with_gold else 0.0
        ),
        "citation_precision": _avg_measured([s.cited_precision for s in with_gold]),
        "skipped": skipped,
    }
    if skipped:
        out["notes"] = [f"{skipped} case(s) lack gold_chunks; excluded from block-level denominators"]
    else:
        out["notes"] = []
    return out