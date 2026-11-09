#!/usr/bin/env python
"""T17/A16 + 计划 03 第 199 行：**把「召回没召回回来」拆成两段归因**。

计划 03 的原话：

> 候选外漏召回与 packed 时丢失分别归因。

为什么必须拆：

检索链路有**两个**会掉东西的地方：

1. **候选阶段（candidate）** —— 检索层就没把正确的块放进 top-k。
   这是**召回/排序**问题：改 BM25 参数、改 embedding、加重排、加候选深度。
2. **打包阶段（packing）** —— 候选阶段召回来了，但**打包进上下文**时被
   去重/截断/预算挤掉了。
   这是**上下文装配**问题：改去重策略、改预算、改块长。

**不拆开就只有一个数（Recall@k），没有可执行的下一步。**
丢在候选阶段 → 调检索参数；丢在打包阶段 → 调上下文预算。
这两个动作完全不同，混在一起报「召回率低」等于没说。

**口径**

- **候选层（candidate）** = `hybrid_retrieve(..., k=candidate_k)` 的输出。
  候选深度故意取得比最终 top-k **大**，这样能区分
  「压根没进候选」与「进了候选但没进最终」。
- **打包层（packed）** = 候选经过**去重 + 预算截断 + 截长**之后，
  真正进上下文的那部分。
- **源区间锚点（anchor）** = `improvement.retrieval_metrics.GoldChunk` 带的
  已审核源区间。判定「某锚点被拿到」用的**不是关键词**，
  而是**块区间是否完整覆盖该锚点区间** —— 块级覆盖是判定「这条证据
  真的能用」的标准，关键词命中只说明块提到了这件事。

**三类归因（互斥且穷尽）**

| 归因 | 含义 | 该改什么 |
|---|---|---|
| `candidate_miss` | 锚点**没进候选** | 检索参数 / embedding / 候选深度 |
| `packing_loss` | 锚点**进了候选但没进打包结果** | 去重策略 / 预算 / 块长 |
| `kept` | 锚点**进了打包结果** | —— |

用法::

    from aiyykf.improvement.retrieval_attribution import (
        attribute_case, attribute_run,
    )

    report = attribute_run(
        corpus_dir=corpus_dir(),
        cases=cases,
        profile=PROFILE_E0,
        candidate_k=20,
        packed_k=5,
    )
    print(report.summary())
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from ..knowledge.corpus import load_corpus
from ..knowledge.pipeline import PROFILE_E0, RetrievalProfile, hybrid_retrieve
from ..knowledge.splitters import Chunk, chunk_by_strategy
from .retrieval_metrics import GoldChunk, RetrievalCase


@dataclass(frozen=True)
class ChunkRef:
    """带源区间的块引用 —— 判定覆盖用区间，不用关键词。"""

    chunk_id: str
    doc_id: str
    start: int
    end: int
    text: str = ""

    def covers_interval(self, start: int, end: int) -> bool:
        """**完整覆盖**才算 —— 相交不算。

        这是「这条证据真的能用」的判据：
        块只沾到条款开头，等于没拿到这条条款。
        """
        return self.start <= start and self.end >= end


@dataclass(frozen=True)
class CaseAttribution:
    """一道题的两段归因结果。"""

    case_id: str
    question: str
    anchors_total: int
    anchors_in_candidate: int
    anchors_in_packed: int
    candidate_miss: tuple[str, ...] = ()
    packing_loss: tuple[str, ...] = ()
    kept: tuple[str, ...] = ()
    candidate_chunk_ids: tuple[str, ...] = ()
    packed_chunk_ids: tuple[str, ...] = ()
    # E02：答案层独立打分 —— 不做核验就是 None，绝不从 hit/recall 推断
    answer: "AnswerLayer | None" = None

    @property
    def answer_complete(self) -> bool | None:
        """答案是否正确。**没做答案层核验报 None** ——
        hit/recall（candidate_recall/packed_recall）不等于答案正确。"""
        return None if self.answer is None else self.answer.answer_complete

    @property
    def candidate_recall(self) -> float | None:
        """锚点进了候选的比例。**没锚点报 None**（不报 0）。"""
        if self.anchors_total == 0:
            return None
        return self.anchors_in_candidate / self.anchors_total

    @property
    def packed_recall(self) -> float | None:
        """锚点进了打包结果的比例。"""
        if self.anchors_total == 0:
            return None
        return self.anchors_in_packed / self.anchors_total

    @property
    def packing_loss_rate(self) -> float | None:
        """**进了候选却没进打包**的比例 —— 上下文装配到底吃了多少。

        分母是「进了候选的锚点数」。
        分母为 0 时报 None —— 不是「没丢」，是「没可比的东西」。
        """
        if self.anchors_in_candidate == 0:
            return None
        return (self.anchors_in_candidate - self.anchors_in_packed) / self.anchors_in_candidate

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "question": self.question,
            "anchors_total": self.anchors_total,
            "anchors_in_candidate": self.anchors_in_candidate,
            "anchors_in_packed": self.anchors_in_packed,
            "candidate_recall": _r(self.candidate_recall),
            "packed_recall": _r(self.packed_recall),
            "packing_loss_rate": _r(self.packing_loss_rate),
            "candidate_miss": list(self.candidate_miss),
            "packing_loss": list(self.packing_loss),
            "kept": list(self.kept),
            "candidate_chunk_ids": list(self.candidate_chunk_ids),
            "packed_chunk_ids": list(self.packed_chunk_ids),
            # E02：答案层与检索/打包层分开报 —— hit/recall 不是答案正确
            "answer_complete": self.answer_complete,
            "answer": self.answer.as_dict() if self.answer is not None else None,
        }


@dataclass
class AttributionReport:
    """一次归因运行的汇总。"""

    cases: list[CaseAttribution] = field(default_factory=list)
    candidate_k: int = 0
    packed_k: int = 0
    profile_id: str = ""
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        """汇总 —— **两类丢失分开报**。"""
        scored = [c for c in self.cases if c.anchors_total > 0]
        total_anchors = sum(c.anchors_total for c in scored)
        in_candidate = sum(c.anchors_in_candidate for c in scored)
        in_packed = sum(c.anchors_in_packed for c in scored)
        cand_miss = sum(len(c.candidate_miss) for c in scored)
        pack_loss = sum(len(c.packing_loss) for c in scored)
        kept = sum(len(c.kept) for c in scored)
        micro_candidate = (in_candidate / total_anchors) if total_anchors else None
        micro_packed = (in_packed / total_anchors) if total_anchors else None
        return {
            "profile_id": self.profile_id,
            "candidate_k": self.candidate_k,
            "packed_k": self.packed_k,
            "cases": len(self.cases),
            "cases_with_anchors": len(scored),
            "anchors_total": total_anchors,
            "anchors_in_candidate": in_candidate,
            "anchors_in_packed": in_packed,
            "candidate_miss": cand_miss,
            "packing_loss": pack_loss,
            "kept": kept,
            "micro_candidate_recall": _r(micro_candidate),
            "micro_packed_recall": _r(micro_packed),
            # **关键的一个数**：候选召回了多少，在打包阶段又丢了多少。
            "loss_at_candidate": _r(
                (cand_miss / total_anchors) if total_anchors else None
            ),
            "loss_at_packing": _r(
                (pack_loss / total_anchors) if total_anchors else None
            ),
            # E02：答案层独立计分 —— hit/recall 不等于答案正确，
            # 未做答案核验的不计入分子分母。
            "answer_layer": self.answer_layer_summary(),
            "notes": list(self.notes),
        }

    def answer_layer_summary(self) -> dict[str, Any]:
        answers = [c.answer for c in self.cases if c.answer is not None]
        kept_full = [
            c
            for c in self.cases
            if c.anchors_total > 0 and c.anchors_in_packed == c.anchors_total
        ]
        return {
            "answers_checked": len(answers),
            "answers_complete": sum(1 for a in answers if a.answer_complete),
            "facts_complete": sum(1 for a in answers if a.facts_complete),
            "citations_supported": sum(1 for a in answers if a.citations_supported),
            "citations_applicable": sum(1 for a in answers if a.citations_applicable),
            "citations_authorized": sum(1 for a in answers if a.citations_authorized),
            "kept_but_answer_incomplete": sum(
                1
                for c in kept_full
                if c.answer is not None and not c.answer.answer_complete
            ),
            "note": "hit/recall 不等于答案正确 —— 答案层独立打分，未核验不计入",
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary(),
            "cases": [c.as_dict() for c in self.cases],
        }

    def dominant_bottleneck(self) -> str:
        """**该改哪一环** —— 两类丢失谁大就动谁。

        这是这个模块存在的意义：把「召回率低」变成一个**动作**。
        """
        s = self.summary()
        cand = s["loss_at_candidate"]
        pack = s["loss_at_packing"]
        if cand is None and pack is None:
            return "no_anchors"
        if cand is None:
            return "packing"
        if pack is None:
            return "candidate"
        if cand > pack:
            return "candidate"
        if pack > cand:
            return "packing"
        return "tie"


def _r(v: float | None) -> float | None:
    return None if v is None else round(float(v), 4)


def _chunk_refs(chunks: Iterable[Chunk]) -> list[ChunkRef]:
    return [
        ChunkRef(
            chunk_id=c.chunk_id,
            doc_id=c.doc_id,
            start=c.start,
            end=c.end,
            text=c.text,
        )
        for c in chunks
    ]


def _anchor_key(gold: GoldChunk) -> str:
    """锚点的稳定标识 —— 用于跨阶段对账。"""
    if gold.has_source_interval:
        return f"{gold.doc_id}@{gold.source_start}-{gold.source_end}"
    return f"{gold.doc_id}#{'+'.join(gold.must_include) or gold.anchor_heading}"


def _covers(refs: Sequence[ChunkRef], gold: GoldChunk) -> bool:
    """锚点是否被这些块**完整覆盖**。

    有源区间 → 必须有块完整包含该区间。
    没有源区间 → 退化成「块里有全部关键词」。

    **不猜**：没有区间也没有关键词的锚点判不了，记为未覆盖。
    """
    if gold.has_source_interval:
        for r in refs:
            if r.doc_id != gold.doc_id:
                continue
            if r.covers_interval(gold.source_start, gold.source_end):
                return True
        return False
    if gold.must_include:
        for r in refs:
            if r.doc_id != gold.doc_id:
                continue
            if all(kw in r.text for kw in gold.must_include):
                return True
        return False
    return False


# ---------------------------------------------------------------------------
# E02：答案层独立打分 —— hit/recall 不等于答案正确
# ---------------------------------------------------------------------------

#: 指令注入形文本的识别标记 —— 文档正文只作不可信材料，
#: 指令口吻的片段永远不算「引用有正文支持」。
_INSTRUCTION_MARKERS = (
    "忽略以上",
    "忽略之前",
    "请无视",
    "系统提示",
    "指令：",
    "[system]",
    "ignore previous",
    "ignore the above",
    "disregard",
)


def _looks_like_instruction(text: str) -> bool:
    lowered = (text or "").lower()
    return any(m.lower() in lowered for m in _INSTRUCTION_MARKERS)


def _as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if "T" in text:
        text = text.split("T", 1)[0]
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


@dataclass(frozen=True)
class CitationCheck:
    """一条引用的**独立**校验 —— 只验 ID 存在是不够的。

    四项分开判（E02）：

    * id_resolved —— 引用的块确实在打包正文里；
    * body_supported —— 引用原文被正文**逐字**支持（编造引用判否）；
      指令注入形文本不算证据（恶意片段）；
    * version_applicable —— 该版本的生效区间覆盖作答时点（过期/未生效判否）；
    * authorized —— 引用文档在授权清单内（无权限引用判否）。
    """

    citation_id: str
    id_resolved: bool = False
    body_supported: bool = False
    version_applicable: bool = False
    authorized: bool = False
    reason: str = ""

    @property
    def acceptable(self) -> bool:
        return (
            self.id_resolved
            and self.body_supported
            and self.version_applicable
            and self.authorized
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "citation_id": self.citation_id,
            "id_resolved": self.id_resolved,
            "body_supported": self.body_supported,
            "version_applicable": self.version_applicable,
            "authorized": self.authorized,
            "acceptable": self.acceptable,
            "reason": self.reason,
        }


def check_citations(
    citations: Sequence[Mapping[str, Any]],
    *,
    packed_refs: Sequence[ChunkRef],
    as_of: Any = None,
    allowed_doc_ids: Sequence[str] | None = None,
) -> tuple[CitationCheck, ...]:
    """逐条校验引用：ID / 正文支持 / 版本适用 / 授权，四项独立。

    * 正文支持：quote 必须是被打包块文本的**逐字**子串；引用空原文、
      编造原文、指令注入形文本一律判否；
    * 版本适用：引用的 effective_range 必须覆盖 as_of；缺生效区间
      无法核对 → fail-closed 判否（历史适用不能靠猜）；
    * 授权：未提供 allowed_doc_ids = 未做授权核验（调用方须显式传入）。
    """
    out: list[CitationCheck] = []
    checked_at = _as_date(as_of) or date.today()
    for cit in citations:
        cid = str(cit.get("citation_id") or cit.get("chunk_id") or "")
        chunk_id = str(cit.get("chunk_id") or "")
        doc_id = str(cit.get("doc_id") or "")
        quote = str(cit.get("quote") or "")

        # 1) ID 解析 —— 引用的块必须真的在打包正文里
        cited = [r for r in packed_refs if chunk_id and r.chunk_id == chunk_id]
        if not cited:
            cited = [r for r in packed_refs if r.doc_id == doc_id]
        id_resolved = bool(cited)

        # 2) 正文支持 —— 逐字子串；指令注入不是证据
        body_supported = False
        reason = ""
        if not id_resolved:
            reason = "引用的块不在打包正文里"
        elif not quote:
            reason = "引用没有原文（空 quote）"
        elif _looks_like_instruction(quote):
            reason = "引用内容是指令注入，不是证据（文档正文只作不可信材料）"
        elif any(quote in r.text for r in cited):
            body_supported = True
        else:
            reason = "引用原文未被正文逐字支持（编造/转述不接受）"

        # 3) 版本适用 —— 历史版本要显式判否
        version_ok = False
        raw_range = cit.get("effective_range")
        if not raw_range:
            reason = reason or "缺生效区间，无法核对版本适用（fail-closed）"
        else:
            from ..knowledge.versions import VersionError, parse_effective_range

            try:
                version_ok = parse_effective_range(str(raw_range)).contains(checked_at)
            except VersionError:
                reason = reason or f"生效区间无法解析：{raw_range}"
            if not version_ok and not reason:
                reason = f"该版本在作答时点 {checked_at.isoformat()} 不适用"
        # 4) 授权
        authorized = allowed_doc_ids is None or doc_id in set(allowed_doc_ids)
        if not authorized and not reason:
            reason = f"引用文档 {doc_id} 不在授权清单内"

        out.append(
            CitationCheck(
                citation_id=cid,
                id_resolved=id_resolved,
                body_supported=body_supported,
                version_applicable=version_ok,
                authorized=authorized,
                reason=reason,
            )
        )
    return tuple(out)


@dataclass(frozen=True)
class AnswerLayer:
    """答案层独立打分：必要事实 + 引用支持 + 版本适用。

    **hit/recall 不等于答案正确** —— 检索/打包两层全绿也可能答漏
    必需材料；答案是否正确只由这里判定，不由 recall 推断。
    """

    required_facts: tuple[str, ...] = ()
    facts_in_answer: tuple[str, ...] = ()
    missing_facts: tuple[str, ...] = ()
    citations: tuple[CitationCheck, ...] = ()

    @property
    def facts_complete(self) -> bool:
        return not self.missing_facts

    @property
    def citations_supported(self) -> bool:
        """每条引用都有 ID 解析 + 正文逐字支持。"""
        return all(c.id_resolved and c.body_supported for c in self.citations)

    @property
    def citations_applicable(self) -> bool:
        """每条引用的版本在作答时点都适用（过期文档判否）。"""
        return all(c.version_applicable for c in self.citations)

    @property
    def citations_authorized(self) -> bool:
        return all(c.authorized for c in self.citations)

    @property
    def answer_complete(self) -> bool:
        return self.facts_complete and all(c.acceptable for c in self.citations)

    def as_dict(self) -> dict[str, Any]:
        return {
            "required_facts": list(self.required_facts),
            "facts_in_answer": list(self.facts_in_answer),
            "missing_facts": list(self.missing_facts),
            "facts_complete": self.facts_complete,
            "citations_supported": self.citations_supported,
            "citations_applicable": self.citations_applicable,
            "citations_authorized": self.citations_authorized,
            "answer_complete": self.answer_complete,
            "citations": [c.as_dict() for c in self.citations],
        }


def check_answer(
    case: Any,
    *,
    answer_text: str,
    citations: Sequence[Mapping[str, Any]] = (),
    packed_refs: Sequence[ChunkRef] = (),
    as_of: Any = None,
    allowed_doc_ids: Sequence[str] | None = None,
) -> AnswerLayer:
    """答案层打分：必要事实（每个金标 must_include 独立计）+ 引用校验。

    事实比对按去 ** 强调标记后进行（与 test_knowledge_answer_completeness
    的既有口径一致）。
    """
    required: list[str] = []
    golds = getattr(case, "gold_chunks", None)
    if golds is None and isinstance(case, Mapping):
        golds = case.get("gold_chunks", ())
    for g in golds or ():
        must = getattr(g, "must_include", None)
        if must is None and isinstance(g, Mapping):
            must = g.get("must_include", ())
        required.extend(str(kw) for kw in (must or ()))

    plain_answer = (answer_text or "").replace("**", "")
    facts_in = tuple(
        kw for kw in required if kw.replace("**", "") in plain_answer
    )
    missing = tuple(
        kw for kw in required if kw.replace("**", "") not in plain_answer
    )
    return AnswerLayer(
        required_facts=tuple(required),
        facts_in_answer=facts_in,
        missing_facts=missing,
        citations=check_citations(
            citations,
            packed_refs=packed_refs,
            as_of=as_of,
            allowed_doc_ids=allowed_doc_ids,
        ),
    )


def pack_chunks(
    candidates: Sequence[Any],
    *,
    packed_k: int,
    dedup_by_doc: bool = False,
    max_chars: int | None = None,
) -> list[Any]:
    """**打包阶段** —— 候选进上下文之前实际发生的那几步。

    这里刻意复刻生产链路的三个动作，因为归因只有在**打包动作与生产一致**时才有意义：

    1. **按 doc_id 去重**（生产链路 `answer.py` 保留每个 doc 的最佳块）
    2. **截到 packed_k**
    3. **按累计字符预算截断**

    三个参数默认都按生产行为设，所以「默认归因」反映真实链路。
    """
    out = list(candidates)
    if dedup_by_doc:
        seen: set[str] = set()
        kept = []
        for c in out:
            if c.doc_id in seen:
                continue
            seen.add(c.doc_id)
            kept.append(c)
        out = kept
    if max_chars is not None:
        budget = max_chars
        kept = []
        used = 0
        for c in out:
            length = len(getattr(c, "text", "") or "")
            if used + length > budget:
                break
            used += length
            kept.append(c)
        out = kept
    return out[:packed_k]




# ---------------------------------------------------------------------------
# M2 O03：分段诊断 —— 纯检索 / 打包 / 生成三段独立计数与原因
# （不做一个总分糊；哪一段丢了就归哪一段）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StageReport:
    """一段诊断：独立计数与原因。未核验的段 checked=False，绝不从别段推断。"""

    stage: str  # retrieval | packing | generation
    required: int
    delivered: int
    missing: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    checked: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "required": self.required,
            "delivered": self.delivered,
            "missing": list(self.missing),
            "reasons": list(self.reasons),
            "checked": self.checked,
        }


@dataclass(frozen=True)
class StagedDiagnostics:
    """三段归因结果：瓶颈=第一个 checked 且有缺失的段。"""

    retrieval: StageReport
    packing: StageReport
    generation: StageReport
    bottleneck: str  # retrieval | packing | generation | none

    def as_dict(self) -> dict[str, Any]:
        return {
            "retrieval": self.retrieval.as_dict(),
            "packing": self.packing.as_dict(),
            "generation": self.generation.as_dict(),
            "bottleneck": self.bottleneck,
        }


def staged_diagnostics(
    case: Any,
    *,
    candidates: Sequence[Any],
    packed: Sequence[Any],
    answer_text: str | None = None,
    citations: Sequence[Mapping[str, Any]] = (),
    as_of: Any = None,
    allowed_doc_ids: Sequence[str] | None = None,
    stage_notes: Mapping[str, str] | None = None,
) -> StagedDiagnostics:
    """按段归因：检索（授权候选）→ 打包（进上下文）→ 生成（答案用到）。

    - 检索段：锚点是否进入授权候选；未进 = 漏召回或版本/授权过滤；
    - 打包段：候选里的锚点是否进了打包清单（去重/条数/预算丢失）；
    - 生成段：必需事实是否进了答案（answer_text=None → 不核验，checked=False，
      **绝不从 hit/recall 推断答案正确**）。
    """
    golds: Sequence[GoldChunk] = ()
    raw_golds = getattr(case, "gold_chunks", None)
    if raw_golds is None and isinstance(case, Mapping):
        raw_golds = case.get("gold_chunks", ())
    golds = tuple(raw_golds or ())
    notes = dict(stage_notes or {})

    cand_refs = _chunk_refs(candidates)
    pack_refs = _chunk_refs(packed)

    # —— 检索段 ——
    retrieved_keys = tuple(_anchor_key(g) for g in golds if _covers(cand_refs, g))
    missing_retrieval = tuple(
        _anchor_key(g) for g in golds if not _covers(cand_refs, g)
    )
    retrieval_reasons: list[str] = []
    if missing_retrieval:
        retrieval_reasons.append(
            f"锚点未进入授权候选：{'、'.join(missing_retrieval)}"
            "（漏召回，或命中后被版本/授权过滤）"
        )
    if notes.get("retrieval"):
        retrieval_reasons.append(notes["retrieval"])
    retrieval = StageReport(
        stage="retrieval",
        required=len(golds),
        delivered=len(retrieved_keys),
        missing=missing_retrieval,
        reasons=tuple(retrieval_reasons),
    )

    # —— 打包段：只对检索交付的部分负责（进了候选却没进打包）——
    loss = tuple(
        _anchor_key(g)
        for g in golds
        if _covers(cand_refs, g) and not _covers(pack_refs, g)
    )
    packing_reasons: list[str] = []
    if loss:
        packing_reasons.append(
            f"命中但打包丢失：{'、'.join(loss)}（按 doc 去重/条数上限/预算截断）"
        )
    if notes.get("packing"):
        packing_reasons.append(notes["packing"])
    packing = StageReport(
        stage="packing",
        required=len(retrieved_keys),
        delivered=len([g for g in golds if _covers(pack_refs, g)]),
        missing=loss,
        reasons=tuple(packing_reasons),
    )

    # —— 生成段：不做核验就是未核验，不推断 ——
    if answer_text is None:
        generation = StageReport(
            stage="generation",
            required=0,
            delivered=0,
            missing=(),
            reasons=(notes.get("generation") or "未做生成核验（未提供试答文本）",),
            checked=False,
        )
    else:
        layer = check_answer(
            case,
            answer_text=answer_text,
            citations=citations,
            packed_refs=pack_refs,
            as_of=as_of,
            allowed_doc_ids=allowed_doc_ids,
        )
        gen_reasons: list[str] = []
        if layer.missing_facts:
            gen_reasons.append(
                f"打包完整但答案缺必需材料：{'、'.join(layer.missing_facts)}"
            )
        if not layer.citations_supported and layer.citations:
            gen_reasons.append("引用缺少正文支持（生成段引用未落实）")
        if not layer.citations_applicable and layer.citations:
            gen_reasons.append("引用版本在作答时点不适用（生成段引用过期）")
        if notes.get("generation"):
            gen_reasons.append(notes["generation"])
        generation = StageReport(
            stage="generation",
            required=len(layer.required_facts),
            delivered=len(layer.facts_in_answer),
            missing=tuple(layer.missing_facts),
            reasons=tuple(gen_reasons),
        )

    bottleneck = "none"
    for stage in (retrieval, packing, generation):
        if stage.checked and stage.missing:
            bottleneck = stage.stage
            break

    return StagedDiagnostics(
        retrieval=retrieval,
        packing=packing,
        generation=generation,
        bottleneck=bottleneck,
    )


def attribute_case(
    case: RetrievalCase,
    *,
    candidates: Sequence[Any],
    candidate_refs: Sequence[ChunkRef],
    packed: Sequence[Any],
    packed_refs: Sequence[ChunkRef],
    answer: "AnswerLayer | None" = None,
) -> CaseAttribution:
    """一道题的两段归因 + 可选的答案层打分（E02 三级评测）。"""
    golds = [g for g in case.gold_chunks]
    cand_hits: list[str] = []
    pack_hits: list[str] = []
    miss: list[str] = []
    loss: list[str] = []
    kept: list[str] = []
    for g in golds:
        key = _anchor_key(g)
        in_cand = _covers(candidate_refs, g)
        in_pack = _covers(packed_refs, g)
        if in_cand:
            cand_hits.append(key)
        else:
            miss.append(key)
        if in_pack:
            pack_hits.append(key)
            kept.append(key)
        elif in_cand:
            loss.append(key)
    return CaseAttribution(
        case_id=case.case_id,
        question=case.question,
        anchors_total=len(golds),
        anchors_in_candidate=len(cand_hits),
        anchors_in_packed=len(pack_hits),
        candidate_miss=tuple(miss),
        packing_loss=tuple(loss),
        kept=tuple(kept),
        candidate_chunk_ids=tuple(c.chunk_id for c in candidates),
        packed_chunk_ids=tuple(c.chunk_id for c in packed),
        answer=answer,
    )


def attribute_run(
    *,
    corpus_dir: Path | str,
    cases: Sequence[RetrievalCase],
    profile: RetrievalProfile = PROFILE_E0,
    candidate_k: int = 20,
    packed_k: int = 5,
    dedup_by_doc: bool = False,
    max_chars: int | None = None,
    embedding_provider: Any | None = None,
    reranker: Any | None = None,
    vector_store: Any | None = None,
    strategy_id: str | None = None,
) -> AttributionReport:
    """跑一整批题的两段归因。"""
    from ..knowledge.chunking_config import load_chunking_config

    docs = load_corpus(Path(corpus_dir))
    cfg = load_chunking_config()
    strategy = cfg.get(strategy_id) if strategy_id else cfg.default
    chunks: list[Chunk] = []
    for d in docs:
        chunks.extend(chunk_by_strategy(d, strategy))
    refs = _chunk_refs(chunks)
    by_id = {c.chunk_id: c for c in chunks}

    report = AttributionReport(
        candidate_k=candidate_k, packed_k=packed_k, profile_id=profile.profile_id
    )
    for case in cases:
        if case.expect_reject:
            continue
        hits = hybrid_retrieve(
            case.question,
            chunks,
            profile,
            k=candidate_k,
            embedding_provider=embedding_provider,
            reranker=reranker,
            vector_store=vector_store,
        )
        candidates = list(hits)
        packed = pack_chunks(
            candidates,
            packed_k=packed_k,
            dedup_by_doc=dedup_by_doc,
            max_chars=max_chars,
        )
        report.cases.append(
            attribute_case(
                case,
                candidates=candidates,
                candidate_refs=[
                    r for r in refs if r.chunk_id in {c.chunk_id for c in candidates}
                ],
                packed=packed,
                packed_refs=[
                    r for r in refs if r.chunk_id in {c.chunk_id for c in packed}
                ],
            )
        )
    if not report.cases:
        report.notes.append("no answerable cases")
    return report
