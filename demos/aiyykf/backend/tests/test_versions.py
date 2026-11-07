"""S10 policy version applicability: effective_range / event / transition parsing."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from aiyykf.knowledge.corpus import DocumentMeta, load_corpus
from aiyykf.knowledge.versions import (
    ApplicabilityEvent,
    ApplicableVersion,
    EffectiveRange,
    TransitionRule,
    VersionError,
    parse_applicability_event,
    parse_effective_range,
    parse_transition_rule,
    resolve_applicable,
)
from aiyykf.knowledge.answer import answer_policy_question

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"


def _doc(
    doc_id: str,
    version: str,
    *,
    category: str = "leave",
    effective_range: str = "2026-01-01/2026-12-31",
    applicability_event: str = "请假申请提交日",
    transition_rule: str = "",
    body: str = "\n# 条款\n\n年假额度按司龄核定。\n",
) -> DocumentMeta:
    return DocumentMeta(
        doc_id=doc_id,
        version=version,
        title=f"测试制度-{doc_id}",
        category=category,
        status="effective",
        effective_range=effective_range,
        applicability_event=applicability_event,
        read_scopes=("employee",),
        content_hash="0" * 64,
        source_path=f"<memory:{doc_id}>",
        body=body,
        transition_rule=transition_rule,
    )


def _write_corpus(root: Path, *docs: DocumentMeta) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    written = {d.category for d in docs}
    stubs = [
        _doc(
            f"POL-STUB-{c.upper()}",
            "1.0",
            category=c,
            applicability_event="测试事件",
            body=f"\n# {c} stub\n\n占位条款。\n",
        )
        for c in (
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
        if c not in written
    ]
    for d in (*docs, *stubs):
        lines = [
            "---",
            f"doc_id: {d.doc_id}",
            f'version: "{d.version}"',
            f"title: {d.title}",
            f"category: {d.category}",
            f"status: {d.status}",
            f"effective_range: {d.effective_range}",
            f"applicability_event: {d.applicability_event}",
            "read_scopes:",
            "  - employee",
        ]
        if d.transition_rule:
            lines.append(f"transition_rule: {d.transition_rule}")
        lines.append("---")
        (root / f"{d.doc_id}.md").write_text("\n".join(lines) + d.body, encoding="utf-8")
    return root


# --- parse_effective_range ---------------------------------------------------


def test_parse_effective_range_closed() -> None:
    er = parse_effective_range("2026-01-01/2026-12-31")
    assert er.start == date(2026, 1, 1)
    assert er.end == date(2026, 12, 31)
    assert er.contains(date(2026, 1, 1))
    assert er.contains(date(2026, 12, 31))
    assert not er.contains(date(2025, 12, 31))
    assert not er.contains(date(2027, 1, 1))


def test_parse_effective_range_open_end() -> None:
    er = parse_effective_range("2026-01-01/")
    assert er.start == date(2026, 1, 1)
    assert er.end is None
    assert er.contains(date(2030, 5, 5))
    assert not er.contains(date(2025, 12, 31))


def test_parse_effective_range_invalid() -> None:
    for bad in ("", "not-a-date", "2026-01-01", "2026-13-01/2026-12-31"):
        with pytest.raises(VersionError):
            parse_effective_range(bad)


# --- parse_applicability_event / transition_rule ------------------------------


def test_parse_applicability_event_alternatives() -> None:
    ae = parse_applicability_event("打卡日或异常申诉提交日")
    assert ae.matches("打卡日")
    assert ae.matches("异常申诉提交日")
    assert not ae.matches("费用发生日")


def test_parse_applicability_event_empty_matches_all() -> None:
    ae = parse_applicability_event("请假申请提交日")
    assert ae.matches("请假申请提交日")
    # None / blank event means no event filter
    assert ae.matches("")


def test_parse_transition_rule() -> None:
    tr = parse_transition_rule("以请假申请提交日判断适用版本")
    assert isinstance(tr, TransitionRule)
    assert "申请提交日" in tr.raw
    assert parse_transition_rule("") is None


# --- resolve_applicable: cross-version leave at boundary dates ----------------


def _two_leave_versions() -> list[DocumentMeta]:
    return [
        _doc(
            "POL-LEAVE-001",
            "1.0",
            effective_range="2025-01-01/2025-12-31",
            transition_rule="以请假申请提交日判断适用版本，不追溯改写已批准单据",
            body="\n# v1.0\n\n年假额度：满 1 年不满 3 年 5 天。\n",
        ),
        _doc(
            "POL-LEAVE-002",
            "2.0",
            effective_range="2026-01-01/2026-12-31",
            transition_rule="以请假申请提交日判断适用版本，不追溯改写已批准单据",
            body="\n# v2.0\n\n年假额度：满 1 年不满 3 年 6 天。\n",
        ),
    ]


def test_resolve_cross_version_before_boundary() -> None:
    docs = _two_leave_versions()
    got = resolve_applicable(docs, date(2025, 11, 20), "请假申请提交日")
    assert [v.doc.version for v in got] == ["1.0"]


def test_resolve_cross_version_on_boundary_start() -> None:
    """as_of = 2026-01-01 是 v2.0 生效首日；不得落入 v1.0。"""
    docs = _two_leave_versions()
    got = resolve_applicable(docs, "2026-01-01", "请假申请提交日")
    assert [v.doc.version for v in got] == ["2.0"]


def test_resolve_cross_version_on_boundary_end() -> None:
    """as_of = 2025-12-31 是 v1.0 末日；仍适用 v1.0。"""
    docs = _two_leave_versions()
    got = resolve_applicable(docs, "2025-12-31", "请假申请提交日")
    assert [v.doc.version for v in got] == ["1.0"]


def test_resolve_after_all_versions() -> None:
    docs = _two_leave_versions()
    assert resolve_applicable(docs, "2027-06-01", "请假申请提交日") == []


def test_resolve_attaches_transition_rule() -> None:
    docs = _two_leave_versions()
    got = resolve_applicable(docs, "2025-11-20", "请假申请提交日")
    assert isinstance(got[0], ApplicableVersion)
    assert isinstance(got[0].effective_range, EffectiveRange)
    assert isinstance(got[0].applicability_event, ApplicabilityEvent)
    assert got[0].transition_rule is not None
    assert "申请提交日" in got[0].transition_rule.raw


def test_resolve_event_filter_excludes_mismatch() -> None:
    docs = _two_leave_versions()
    assert resolve_applicable(docs, "2025-11-20", "费用发生日") == []
    # event=None means no event filter
    assert len(resolve_applicable(docs, "2025-11-20", None)) == 1


# --- conflict shown not hidden ------------------------------------------------


def test_resolve_conflict_returns_all_overlapping() -> None:
    """生效区间重叠时不得静默取一条——冲突须完整返回。"""
    docs = [
        _doc("POL-LEAVE-001", "1.0", effective_range="2025-01-01/2026-06-30"),
        _doc("POL-LEAVE-002", "2.0", effective_range="2026-01-01/2026-12-31"),
    ]
    got = resolve_applicable(docs, "2026-03-01", "请假申请提交日")
    assert sorted(v.doc.version for v in got) == ["1.0", "2.0"]


def test_answer_conflict_shown_not_hidden(tmp_path: Path) -> None:
    root = _write_corpus(
        tmp_path / "corpus",
        _doc(
            "POL-LEAVE-001",
            "1.0",
            effective_range="2025-01-01/2026-06-30",
            transition_rule="以请假申请提交日判断适用版本",
            body="\n# v1.0 年假\n\n年假额度：满 1 年不满 3 年 5 天。\n",
        ),
        _doc(
            "POL-LEAVE-002",
            "2.0",
            effective_range="2026-01-01/2026-12-31",
            transition_rule="以请假申请提交日判断适用版本",
            body="\n# v2.0 年假\n\n年假额度：满 1 年不满 3 年 6 天。\n",
        ),
        _doc(
            "POL-COMPANY-001",
            "1.0",
            category="company",
            effective_range="2026-01-01/2026-12-31",
            applicability_event="雇佣关系存续期间",
            body="\n# 员工手册\n\n入职须知。\n",
        ),
    )
    out = answer_policy_question(
        "年假额度怎么算？",
        root,
        ctx=None,
        as_of="2026-03-01",
        event="请假申请提交日",
    )
    versions = [c["version"] for c in out["citations"]]
    assert "1.0" in versions and "2.0" in versions, out["citations"]
    assert "冲突" in out["answer"] or "并列" in out["answer"] or "多个" in out["answer"]


# --- answer_policy_question: as_of → citations -------------------------------


def test_answer_citations_include_version_and_effective_range() -> None:
    out = answer_policy_question("请病假连续两天需要什么材料？", CORPUS_DIR, ctx=None)
    assert out["citations"]
    for c in out["citations"]:
        assert c["version"]
        assert c["effective_range"]
        assert "/" in c["effective_range"]


def test_answer_as_of_boundary_leave(tmp_path: Path) -> None:
    root = _write_corpus(tmp_path / "corpus", *_two_leave_versions())
    out_before = answer_policy_question(
        "年假额度怎么算？",
        root,
        ctx=None,
        as_of="2025-11-20",
        event="请假申请提交日",
    )
    out_after = answer_policy_question(
        "年假额度怎么算？",
        root,
        ctx=None,
        as_of="2026-01-01",
        event="请假申请提交日",
    )
    assert [c["version"] for c in out_before["citations"]] == ["1.0"]
    assert [c["version"] for c in out_after["citations"]] == ["2.0"]
    for out in (out_before, out_after):
        for c in out["citations"]:
            assert c["effective_range"]
            assert c["version"]


def test_answer_as_of_no_applicable_version(tmp_path: Path) -> None:
    root = _write_corpus(tmp_path / "corpus", *_two_leave_versions())
    out = answer_policy_question(
        "年假额度怎么算？",
        root,
        ctx=None,
        as_of="2024-06-01",
        event="请假申请提交日",
    )
    assert out["mode"] == "needs_clarification"
    assert out["citations"] == []
    assert "适用" in out["answer"] or "生效" in out["answer"]


def test_real_corpus_leave_has_transition_or_version_fields() -> None:
    docs = [d for d in load_corpus(CORPUS_DIR) if d.category == "leave"]
    assert docs
    for d in docs:
        assert d.effective_range
        assert d.applicability_event
