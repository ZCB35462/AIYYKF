"""T17/A16 + 计划 03 第 199 行：候选召回 vs 打包丢失的**分别归因**。

守的核心一句话：

> **「召回率低」不是一个可执行的下一步。**
> 丢在候选阶段 → 调检索参数；丢在打包阶段 → 调上下文预算。

所以这个模块必须能把两者**分开报**，而且三种归因互斥且穷尽：
`candidate_miss` / `packing_loss` / `kept`。

还要守：

- **没测报 None，不报 0** —— 没有锚点的题不参与分母
- **覆盖判定用源区间**，相交不算覆盖；没有区间才退回关键词
- **分母写清楚** —— packing_loss_rate 的分母是「进了候选的锚点数」
"""

from __future__ import annotations

import pytest

from aiyykf.improvement.retrieval_attribution import (
    AttributionReport,
    CaseAttribution,
    ChunkRef,
    attribute_case,
    attribute_run,
    pack_chunks,
)


def _ref(cid: str, doc: str, start: int, end: int, text: str = "") -> ChunkRef:
    return ChunkRef(chunk_id=cid, doc_id=doc, start=start, end=end, text=text)


def _gold(doc: str, start: int | None = None, end: int | None = None, **kw):
    """建一条金标准单位。

    **必须用关键字传 source_start/source_end** ——
    GoldChunk 的位置参数里夹着 rationale / chunk_id，
    位置传值会静默落到错字段上（实测踩过：source_start 落到了 rationale）。
    """
    from aiyykf.improvement.retrieval_metrics import GoldChunk

    return GoldChunk(
        doc_id=doc,
        must_include=kw.pop("must_include", ()),
        source_start=start,
        source_end=end,
        **kw,
    )


# --- 覆盖判定 ---


def test_a_chunk_covering_only_half_the_interval_does_not_cover() -> None:
    """**相交不算覆盖** —— 沾到条款开头等于没拿到条款。"""
    from aiyykf.improvement.retrieval_attribution import _covers

    g = _gold("POL-A", 100, 200)
    assert _covers([_ref("c0", "POL-A", 100, 150)], g) is False
    assert _covers([_ref("c0", "POL-A", 90, 210)], g) is True


def test_a_chunk_from_another_document_never_covers() -> None:
    from aiyykf.improvement.retrieval_attribution import _covers

    g = _gold("POL-A", 100, 200)
    assert _covers([_ref("c0", "POL-B", 100, 200)], g) is False


def test_without_an_interval_coverage_falls_back_to_keywords() -> None:
    from aiyykf.improvement.retrieval_attribution import _covers

    g = _gold("POL-A", must_include=("甲", "乙"))
    assert _covers([_ref("c0", "POL-A", 0, 1, "甲乙")], g) is True
    assert _covers([_ref("c0", "POL-A", 0, 1, "甲")], g) is False


def test_an_anchor_with_neither_interval_nor_keywords_is_not_guessed() -> None:
    """**判不了就判不了** —— 不猜成覆盖。"""
    from aiyykf.improvement.retrieval_attribution import _covers

    g = _gold("POL-A")
    assert _covers([_ref("c0", "POL-A", 0, 1, "任意文本")], g) is False


# --- 三种归因互斥且穷尽 ---


def _case(golds):
    from aiyykf.improvement.retrieval_metrics import RetrievalCase

    return RetrievalCase(
        case_id="c1",
        question="q",
        expected_doc_id="POL-A",
        gold_chunks=tuple(golds),
    )


def test_the_three_attributions_are_mutually_exclusive_and_exhaustive() -> None:
    """**每个锚点必须且只能落进一类** —— 归因表能对上账。"""
    case = _case([_gold("POL-A", 10, 20), _gold("POL-B", 30, 40)])
    attr = attribute_case(
        case,
        candidates=[_ref("c0", "POL-A", 10, 20)],
        candidate_refs=[_ref("c0", "POL-A", 10, 20)],
        packed=[],
        packed_refs=[],
    )
    assert attr.anchors_total == 2
    assert len(attr.candidate_miss) == 1
    assert len(attr.packing_loss) == 1
    assert len(attr.kept) == 0
    # 三类之和 == 锚点总数
    assert (
        len(attr.candidate_miss) + len(attr.packing_loss) + len(attr.kept)
        == attr.anchors_total
    )


def test_an_anchor_in_candidates_but_not_packed_is_packing_loss() -> None:
    """**进了候选没进打包 → 打包阶段丢的** —— 这正是要区分的那一类。"""
    case = _case([_gold("POL-A", 10, 20)])
    attr = attribute_case(
        case,
        candidates=[_ref("c0", "POL-A", 10, 20)],
        candidate_refs=[_ref("c0", "POL-A", 10, 20)],
        packed=[],
        packed_refs=[],
    )
    assert attr.packing_loss == ("POL-A@10-20",)
    assert attr.candidate_miss == ()
    assert attr.anchors_in_candidate == 1
    assert attr.anchors_in_packed == 0


def test_an_anchor_outside_candidates_is_candidate_miss() -> None:
    case = _case([_gold("POL-A", 10, 20)])
    attr = attribute_case(
        case,
        candidates=[_ref("c0", "POL-B", 0, 5)],
        candidate_refs=[_ref("c0", "POL-B", 0, 5)],
        packed=[_ref("c0", "POL-B", 0, 5)],
        packed_refs=[_ref("c0", "POL-B", 0, 5)],
    )
    assert attr.candidate_miss == ("POL-A@10-20",)
    assert attr.packing_loss == ()


# --- 分母 ---


def test_packing_loss_rate_divides_by_anchors_in_candidate() -> None:
    """**分母是「进了候选的锚点数」** —— 不是锚点总数。"""
    case = _case([_gold("POL-A", 10, 20), _gold("POL-B", 30, 40)])
    attr = attribute_case(
        case,
        candidates=[_ref("c0", "POL-A", 10, 20)],
        candidate_refs=[_ref("c0", "POL-A", 10, 20)],
        packed=[],
        packed_refs=[],
    )
    # 候选里只有 1 个锚点，打包阶段把它丢了 → 丢 100%
    assert attr.packing_loss_rate == pytest.approx(1.0)


def test_packing_loss_rate_is_none_when_nothing_was_in_candidate() -> None:
    """**没有可比的东西时报 None** —— 不是「没丢」，是「无从比起」。"""
    case = _case([_gold("POL-A", 10, 20)])
    attr = attribute_case(
        case,
        candidates=[],
        candidate_refs=[],
        packed=[],
        packed_refs=[],
    )
    assert attr.packing_loss_rate is None
    assert attr.candidate_recall == pytest.approx(0.0)


def test_a_case_without_anchors_reports_none_not_zero() -> None:
    """**没锚点的题不参与分母** —— 报 0 会把「没测」说成「一条都没召回」。"""
    case = _case([])
    attr = attribute_case(
        case, candidates=[], candidate_refs=[], packed=[], packed_refs=[]
    )
    assert attr.candidate_recall is None
    assert attr.packed_recall is None
    assert attr.packing_loss_rate is None


# --- 汇总 ---


def test_the_report_splits_the_two_losses() -> None:
    rep = AttributionReport(candidate_k=20, packed_k=5, profile_id="E0-bm25")
    rep.cases.append(
        CaseAttribution(
            case_id="a",
            question="q",
            anchors_total=4,
            anchors_in_candidate=3,
            anchors_in_packed=2,
            candidate_miss=("m1",),
            packing_loss=("p1",),
            kept=("k1", "k2"),
        )
    )
    s = rep.summary()
    assert s["anchors_total"] == 4
    assert s["candidate_miss"] == 1
    assert s["packing_loss"] == 1
    assert s["kept"] == 2
    assert s["loss_at_candidate"] == pytest.approx(0.25)
    assert s["loss_at_packing"] == pytest.approx(0.25)


def test_the_report_names_the_bottleneck() -> None:
    """**归因的落点是「该改哪一环」** —— 不是一个没有下文的数字。"""
    rep = AttributionReport()
    rep.cases.append(
        CaseAttribution(
            case_id="a",
            question="q",
            anchors_total=4,
            anchors_in_candidate=3,
            anchors_in_packed=3,
            candidate_miss=("m1",),
            packing_loss=(),
            kept=("k1", "k2", "k3"),
        )
    )
    assert rep.dominant_bottleneck() == "candidate"

    rep2 = AttributionReport()
    rep2.cases.append(
        CaseAttribution(
            case_id="a",
            question="q",
            anchors_total=4,
            anchors_in_candidate=4,
            anchors_in_packed=1,
            candidate_miss=(),
            packing_loss=("p1", "p2", "p3"),
            kept=("k1",),
        )
    )
    assert rep2.dominant_bottleneck() == "packing"


def test_a_report_with_no_anchors_says_so() -> None:
    rep = AttributionReport()
    rep.cases.append(
        CaseAttribution(
            case_id="a",
            question="q",
            anchors_total=0,
            anchors_in_candidate=0,
            anchors_in_packed=0,
        )
    )
    s = rep.summary()
    assert s["micro_candidate_recall"] is None
    assert s["loss_at_candidate"] is None
    assert rep.dominant_bottleneck() == "no_anchors"


# --- 打包动作 ---


class _FakeChunk:
    def __init__(self, cid: str, doc: str, text: str) -> None:
        self.chunk_id = cid
        self.doc_id = doc
        self.text = text


def test_packing_dedup_by_doc_keeps_only_the_first_block_of_each_document() -> None:
    """**按 doc 去重会丢同一文档的其它块** —— 这正是多锚点题要的块。"""
    chunks = [
        _FakeChunk("c0", "POL-A", "x"),
        _FakeChunk("c1", "POL-A", "y"),
        _FakeChunk("c2", "POL-B", "z"),
    ]
    kept = pack_chunks(chunks, packed_k=5, dedup_by_doc=True)
    assert [c.chunk_id for c in kept] == ["c0", "c2"]


def test_packing_without_dedup_keeps_both_blocks_of_the_same_document() -> None:
    chunks = [
        _FakeChunk("c0", "POL-A", "x"),
        _FakeChunk("c1", "POL-A", "y"),
    ]
    kept = pack_chunks(chunks, packed_k=5, dedup_by_doc=False)
    assert [c.chunk_id for c in kept] == ["c0", "c1"]


def test_packing_truncates_to_packed_k() -> None:
    chunks = [_FakeChunk(f"c{i}", "POL-A", "x") for i in range(10)]
    kept = pack_chunks(chunks, packed_k=3)
    assert len(kept) == 3


def test_packing_respects_the_character_budget() -> None:
    chunks = [
        _FakeChunk("c0", "POL-A", "a" * 60),
        _FakeChunk("c1", "POL-B", "b" * 60),
    ]
    kept = pack_chunks(chunks, packed_k=5, max_chars=100)
    assert [c.chunk_id for c in kept] == ["c0"]


# --- 端到端（真语料 + 真保留集）---


def test_the_attribution_runs_on_the_real_holdout_and_finds_the_packing_loss() -> None:
    """**真实数据上必须能分出两类丢失。**

    实测（2026-11-08，保留集 52 题，E0-bm25，候选 20 / 打包 5）：

    - 不去重：候选 59/59 锚点全召回，打包后仍 59/59 —— 两段都不丢
    - **按 doc 去重：打包后只剩 54/59 —— 打包阶段丢了 5 个锚点**

    丢的都是**同一文档的第二个块** ——
    多锚点题（如「盘点差异要谁签字？超过多少钱还要加签？」）
    需要同一份制度的两个章节，**按 doc 去重正好把第二块扔了**。

    这个发现只有在拆开两段归因时才看得见：
    合并成一个「Recall@k」的话，只会看到「5/59 没召回来」，
    然后去调检索参数 —— **而检索参数一点问题都没有**。
    """
    from pathlib import Path

    from aiyykf.core.assets import corpus_dir
    from aiyykf.improvement.retrieval_eval import load_retrieval_cases
    from aiyykf.knowledge.pipeline import PROFILE_E0

    eval_dir = Path(__file__).resolve().parents[2] / "eval"
    cases = load_retrieval_cases(eval_dir, "rag_holdout_cases.json")
    answerable = [c for c in cases if not c.expect_reject]
    assert len(answerable) >= 40

    # 不去重：两段都不该丢
    plain = attribute_run(
        corpus_dir=corpus_dir(),
        cases=cases,
        profile=PROFILE_E0,
        candidate_k=20,
        packed_k=5,
    )
    s = plain.summary()
    assert s["anchors_total"] >= 50
    assert s["anchors_in_candidate"] == s["anchors_total"], s
    assert s["anchors_in_packed"] == s["anchors_total"], s

    # 按 doc 去重：打包阶段必须真的丢东西，且归因到 packing
    dedup = attribute_run(
        corpus_dir=corpus_dir(),
        cases=cases,
        profile=PROFILE_E0,
        candidate_k=20,
        packed_k=5,
        dedup_by_doc=True,
    )
    s2 = dedup.summary()
    assert s2["anchors_in_candidate"] == s2["anchors_total"], s2
    assert s2["anchors_in_packed"] < s2["anchors_in_candidate"], s2
    assert s2["candidate_miss"] == 0, s2
    assert s2["packing_loss"] > 0, s2
    assert dedup.dominant_bottleneck() == "packing"
