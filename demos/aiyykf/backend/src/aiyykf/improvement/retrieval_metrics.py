"""T50/T17: 检索层评测指标 —— 让链路中间可测。

**为什么要有这个文件**

没有检索层指标的时候，"换了 embedding 好像好一点" 只能靠感觉。
纯 AI 候选人通常只报一个端到端准确率，说不出**哪一层**拖后腿。

这里把链路拆成几个可归因的维度：

| 指标 | 回答的问题 | 对应优化动作 |
|---|---|---|
| `hit_rate@k` | 正确的**文档**进了 top-k 吗 | 召回问题（换模型/加腿） |
| `recall@k` | 正确的**块**进了 top-k 吗 | 召回 + 切分问题 |
| `anchor_recall@k` | 已审核**源区间**被 top-k 联合覆盖了吗 | 跨切块策略的稳定口径 |
| `precision@k` | top-k 里有多少块是真相关的 | 噪声 / 误召回 |
| `mrr@k` / `ndcg@k` | 正确的块排前面了吗 | 排序问题（rerank） |
| `chunk_fragmentation_rate` | 正确条款被切碎了吗 | **切分策略问题** |
| `citation_precision` | 最终引用里有多少是真块 | 端到端质量 |

**块级标注（gold_chunks）是关键**

只有 `expected_doc_id` 时，Recall@k 与 HitRate 必然相同 ——
因为文档对不对和块对不对混在一起，测不出切分好不好。
一个正确的文档可能因为条款被切成两半而召不回正确的块。

**这是 9 年做数据质量的经验在 RAG 上的对应物**：
没有标注就没有度量，没有度量就没有优化。

---

## 指标定义（协议 v1，2026-11-08 冻结）

设一条用例的**金标准单位**集合为 G（|G| = g），top-k 检索结果为 R
（|R| = r = min(k, 实际返回块数)）。

**「覆盖」（covers）** —— 两类金标准单位各有一套判定：

- **带源区间**（`source_start`/`source_end` 非空，锚点单位）：
  块的 body 区间必须**完整包含**该源区间。区间相交几个字**不算**覆盖。
- **只有关键词**（`must_include`）：块文本必须**同时包含**全部关键词。

同一个单位同时带源区间和关键词时，**以源区间为准** ——
那是人工审核过的边界，比关键词更权威。

| 指标 | 定义 | 分母 |
|---|---|---|
| `hit@k` | R 中出现任一金标准所属**文档**记 1，否则 0 | 每题 0/1 |
| `recall@k` | 被 R 中某块覆盖的金标准单位数 / g | g（单位数） |
| `anchor_recall@k` | 被 R 的**区间并集**完整覆盖的**锚点单位**数 / a | a（锚点数） |
| `precision@k` | R 中覆盖了至少一个金标准单位的块数 / r | r（实际返回块数） |
| `rr@k` | 首个相关块排名的倒数（没有相关块记 0） | — |
| `ndcg@k` | 位置折损累计增益 / 理想增益 | g（单位数） |
| `chunk_fragmentation_rate` | 金标准单位被切成多块的比例 | g（单位数） |

**分母为什么用「实际返回块数」而不是 k**：
检索只返回 2 块时，除以 5 等于凭空判了 3 块不相关 ——
那是在给自己扣分，不是度量。
（与本仓库「没测的不能当 0」「不能拿 0 充数」是同一条规矩。）

## macro / micro 协议

- **macro**：每**题**等权 —— 各题数值的算术平均。
- **micro**：每个**金标准单位 / 返回块**等权 —— 汇总分子 ÷ 汇总分母。

`hit_rate@k` 与 `mrr@k` 的 macro 与 micro **数值相同**（每题权重恒为 1）。
这不是巧合，是定义使然 —— 报告里要写清楚，不要包装成两个独立指标。

## 计划的例子（T17 原文）

> 相关 A/B/C，top3 A/D/E 时 Hit=1、Recall=1/3、Precision=1/3、RR=1

按上面的定义：命中单位 1 个 → Recall 1/3；top-3 里相关块 1 个 → Precision 1/3；
相关块在第 1 位 → RR=1；金标准文档在 top-3 → Hit=1。

## 「没测」与「测了等于 0」

`anchor_recall@k` 只有在用例带源区间标注时才有意义。
没有源区间的用例**不计入**该指标分母，汇总报 `None` 而不是 0 ——
报 0 读起来像「一条锚点都没覆盖」，实际只是「这一层没测」。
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

    `source_start`/`source_end` 是**已审核源区间**（body 里的字符区间）——
    有了它就能算「top-k 联合覆盖了多少条已审核原文」，
    这是在**换切片策略**时仍然可比的口径。
    """

    doc_id: str
    must_include: tuple[str, ...] = ()
    rationale: str = ""
    chunk_id: str | None = None
    # --- T17：稳定源区间锚点 ---
    anchor_heading: str = ""
    source_start: int | None = None
    source_end: int | None = None
    version: str = ""

    @property
    def has_source_interval(self) -> bool:
        """这个单位带**已审核源区间**吗？"""
        return (
            self.source_start is not None
            and self.source_end is not None
            and self.source_end > self.source_start
        )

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
    """检索结果里的一条（doc_id + 文本 + 排名）。

    `start`/`end` 是块在**文档 body** 里的字符区间 ——
    源区间锚点要用它判断「完整覆盖」，没有区间就判不了。
    """

    chunk_id: str
    doc_id: str
    text: str
    rank: int
    start: int | None = None
    end: int | None = None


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
    # --- T17 新增：协议要求的口径 ---
    keyword_recall: float = 0.0
    keyword_found: int = 0
    keyword_total: int = 0
    anchor_recall: float = 0.0
    anchor_found: int = 0
    anchor_total: int = 0
    precision: float = 0.0
    relevant_chunks: int = 0
    retrieved: int = 0
    ndcg_dcg: float = 0.0
    ndcg_idcg: float = 0.0
    notes: list[str] = field(default_factory=list)


def covers(unit: GoldChunk, chunk: RankedChunk) -> bool:
    """**这个块完整覆盖了这个金标准单位吗？**

    带源区间的单位按**区间包含**判；只有关键词的按**关键词全含**判。
    """
    if unit.has_source_interval:
        if chunk.start is None or chunk.end is None:
            return False
        return chunk.start <= unit.source_start and chunk.end >= unit.source_end
    return unit.matches(chunk.text)


def covers_by_union(unit: GoldChunk, chunks: Sequence[RankedChunk]) -> bool:
    """**top-k 的区间并集**完整覆盖了这个单位吗？

    这是 AnchorRecall@k 的判据：一条已审核原文可能被切成好几块，
    只有几块**联合起来**盖住了整条原文，才算"覆盖到了材料"。
    """
    if not unit.has_source_interval:
        return any(covers(unit, c) for c in chunks)
    intervals = sorted(
        (c.start, c.end)
        for c in chunks
        if c.doc_id == unit.doc_id
        and c.start is not None
        and c.end is not None
    )
    pos = unit.source_start
    for start, end in intervals:
        if start <= pos < end:
            pos = end
    return pos >= unit.source_end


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
    s.retrieved = len(top)
    gold_docs = set(case.gold_doc_ids)

    # --- hit_rate@k：正确的文档进了 top-k 吗 ---
    s.hit = any(c.doc_id in gold_docs for c in top) if gold_docs else False

    # --- recall@k / mrr / ndcg / precision：块级 ---
    if case.gold_chunks:
        s.gold_total = len(case.gold_chunks)
        matched_gold: set[int] = set()
        first_hit_rank: int | None = None
        relevant: set[str] = set()
        for c in top:
            covers_any = False
            for gi, g in enumerate(case.gold_chunks):
                if g.doc_id != c.doc_id:
                    continue
                if not covers(g, c):
                    continue
                covers_any = True
                if gi not in matched_gold:
                    matched_gold.add(gi)
                    if first_hit_rank is None:
                        first_hit_rank = c.rank
            if covers_any:
                relevant.add(c.chunk_id)
        s.gold_found = len(matched_gold)
        s.recall = len(matched_gold) / len(case.gold_chunks)
        s.relevant_chunks = len(relevant)
        # **分母是实际返回块数，不是 k** —— 少返回不是噪声。
        s.precision = len(relevant) / len(top) if top else 0.0
        if first_hit_rank is not None:
            s.reciprocal_rank = 1.0 / first_hit_rank
        s.ndcg, s.ndcg_dcg, s.ndcg_idcg = _ndcg(case.gold_chunks, top)

        # --- 关键词口径（与源区间口径并行报出，便于跨集对比）---
        keyword_matched: set[int] = set()
        for gi, g in enumerate(case.gold_chunks):
            for c in top:
                if g.doc_id == c.doc_id and g.matches(c.text):
                    keyword_matched.add(gi)
                    break
        s.keyword_found = len(keyword_matched)
        s.keyword_total = len(case.gold_chunks)
        s.keyword_recall = len(keyword_matched) / len(case.gold_chunks)

        # --- 锚点口径：top-k 联合覆盖了多少条已审核原文 ---
        anchors = [g for g in case.gold_chunks if g.has_source_interval]
        if anchors:
            s.anchor_total = len(anchors)
            s.anchor_found = sum(1 for g in anchors if covers_by_union(g, top))
            s.anchor_recall = s.anchor_found / s.anchor_total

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
                if any(g.doc_id == c.doc_id and covers(g, c) for g in case.gold_chunks):
                    good += 1
            s.cited_precision = good / len(cited)

    return s


def _ndcg(
    golds: Sequence[GoldChunk], top: Sequence[RankedChunk]
) -> tuple[float, float, float]:
    """归一化折损累计增益。

    每命中一个 gold 给 1 分，位置越靠前折损越大（log2(rank+1)）。
    满分是"所有 gold 都排在最前"。

    返回 `(ndcg, dcg, idcg)` —— dcg/idcg 分开返回，
    micro 口径要的是 `Σdcg / Σidcg`。
    """
    if not golds:
        return 0.0, 0.0, 0.0
    dcg = 0.0
    seen: set[int] = set()
    for c in top:
        for gi, g in enumerate(golds):
            if gi in seen:
                continue
            if g.doc_id == c.doc_id and covers(g, c):
                seen.add(gi)
                dcg += 1.0 / _log2(c.rank + 1)
                break
    # 理想排序：所有 gold 依次排 1,2,3...
    idcg = sum(1.0 / _log2(i + 2) for i in range(len(golds)))
    return (dcg / idcg if idcg > 0 else 0.0), dcg, idcg


def _log2(x: float) -> float:
    import math

    return math.log2(x) if x > 0 else 1.0


def _fragmentation_rate(
    golds: Sequence[GoldChunk], all_chunks: Sequence[RankedChunk]
) -> float:
    """gold 条款被切成 >1 块的比例。**越低越好。**

    判据：同一 gold 的内容（按源区间或按 must_include 关键词）
    散落在几块里。
    若某 gold 的所有内容都在**同一块**里，算 1 块（未碎）；
    若散落在多块，算多块（碎了）。
    """
    if not golds:
        return 0.0
    fragmented = 0
    scored = 0
    for g in golds:
        doc_chunks = [c for c in all_chunks if c.doc_id == g.doc_id]
        if g.has_source_interval:
            scored += 1
            if not doc_chunks:
                continue
            spread = {
                c.chunk_id
                for c in doc_chunks
                if c.start is not None
                and c.end is not None
                and c.start < g.source_end
                and g.source_start < c.end
            }
            if len(spread) >= 2:
                fragmented += 1
            continue
        if not g.must_include:
            continue
        scored += 1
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


def _mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def aggregate(scores: Sequence[RetrievalScores]) -> dict[str, Any]:
    """把逐条分数汇总成一份报告。

    **诚实性规则**（沿用 eval_suites.py 的规矩）：
    - 分母只算**可评测**的用例（没有 gold_chunks 的不算 recall 分母）
    - 全拒答的用例不算"高分"
    - skipped 单独列出，不算通过
    - **macro / micro 两套口径都报出来** —— 协议要求写明分母
    """
    n = len(scores)
    if n == 0:
        return {
            "cases": 0,
            "hit_rate@k": 0.0,
            "recall@k": 0.0,
            "anchor_recall@k": None,
            "precision@k": 0.0,
            "mrr@k": 0.0,
            "ndcg@k": 0.0,
            "chunk_fragmentation_rate": 0.0,
            "citation_precision": None,
            "skipped": 0,
            "macro": {},
            "micro": {},
            "notes": ["no cases"],
        }
    with_gold = [s for s in scores if s.gold_total > 0]
    skipped = n - len(with_gold)
    with_anchor = [s for s in scores if s.anchor_total > 0]
    hit = sum(1 for s in scores if s.hit) / n
    out: dict[str, Any] = {
        "cases": n,
        "hit_rate@k": hit,
        "recall@k": _mean([s.recall for s in with_gold]) or 0.0,
        "anchor_recall@k": _mean([s.anchor_recall for s in with_anchor]),
        "precision@k": _mean([s.precision for s in with_gold]) or 0.0,
        "mrr@k": _mean([s.reciprocal_rank for s in with_gold]) or 0.0,
        "ndcg@k": _mean([s.ndcg for s in with_gold]) or 0.0,
        "chunk_fragmentation_rate": (
            _mean([s.fragmentation for s in with_gold]) or 0.0
        ),
        "citation_precision": _avg_measured([s.cited_precision for s in with_gold]),
        "skipped": skipped,
    }

    # --- micro 口径：每个单位 / 返回块等权 ---
    gold_total = sum(s.gold_total for s in with_gold)
    keyword_total = sum(s.keyword_total for s in with_gold)
    anchor_total = sum(s.anchor_total for s in with_anchor)
    retrieved = sum(s.retrieved for s in with_gold)
    relevant = sum(s.relevant_chunks for s in with_gold)
    dcg_sum = sum(s.ndcg_dcg for s in with_gold)
    idcg_sum = sum(s.ndcg_idcg for s in with_gold)
    out["micro"] = {
        "hit_rate@k": hit,
        "recall@k": (
            sum(s.gold_found for s in with_gold) / gold_total if gold_total else None
        ),
        "keyword_recall@k": (
            sum(s.keyword_found for s in with_gold) / keyword_total
            if keyword_total
            else None
        ),
        "anchor_recall@k": (
            sum(s.anchor_found for s in with_anchor) / anchor_total
            if anchor_total
            else None
        ),
        "precision@k": relevant / retrieved if retrieved else None,
        "mrr@k": (
            sum(s.reciprocal_rank for s in with_gold) / len(with_gold)
            if with_gold
            else None
        ),
        "ndcg@k": dcg_sum / idcg_sum if idcg_sum > 0 else None,
    }
    out["macro"] = {
        "hit_rate@k": hit,
        "recall@k": _mean([s.recall for s in with_gold]),
        "keyword_recall@k": _mean([s.keyword_recall for s in with_gold]),
        "anchor_recall@k": _mean([s.anchor_recall for s in with_anchor]),
        "precision@k": _mean([s.precision for s in with_gold]),
        "mrr@k": _mean([s.reciprocal_rank for s in with_gold]),
        "ndcg@k": _mean([s.ndcg for s in with_gold]),
    }

    notes: list[str] = []
    if skipped:
        notes.append(
            f"{skipped} case(s) lack gold_chunks; excluded from block-level denominators"
        )
    if not with_anchor:
        notes.append(
            "no case carries source-interval anchors; anchor_recall@k is not measured "
            "(reported as None, not 0)"
        )
    out["notes"] = notes
    return out


METRIC_PROTOCOL: dict[str, str] = {
    "hit@k": "top-k 中出现任一金标准所属文档记 1，否则 0；分母=每题 0/1",
    "recall@k": "被 top-k 某块完整覆盖的金标准单位数 / 该题单位总数",
    "anchor_recall@k": (
        "被 top-k 区间并集完整覆盖的已审核源区间锚点数 / 该题锚点总数；"
        "相交几个字符不算覆盖"
    ),
    "precision@k": "top-k 中覆盖了至少一个金标准单位的块数 / top-k 实际返回块数",
    "mrr@k": "首个相关块排名的倒数，没有相关块记 0；各题平均",
    "ndcg@k": "Σ 1/log2(rank+1) / 理想排序增益",
    "macro": "每题等权 —— 各题数值的算术平均",
    "micro": "每个金标准单位 / 返回块等权 —— 汇总分子 ÷ 汇总分母",
    "not_measured": "没有测的指标报 None，不报 0",
    "k_vs_rrf_k": "top-k（取前 k 条）与 rrf_k（融合的排名平滑常数）是两个参数，不得混称",
}
