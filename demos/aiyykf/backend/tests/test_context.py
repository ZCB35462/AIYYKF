"""A9: the answer context, tested on its own.

Plan 03 (T10) promised 'tests/test_context.py' and named it in the
acceptance command. The file never existed.

"Context" here means the answer's **version context**: which version of
which document actually governed the answer, which superseded versions
were cited anyway, and how the cut-over is decided.

The defect this exists to prevent (T35): when the caller did not pass an
as_of date, every version was retrieved, so a superseded policy and the
current one were cited side by side with no declaration. The reader
could not tell which one governs -- and a policy answer that points at
the wrong version is worse than no answer.

So the contract is:

    an answer must say which version it resolved at, which versions it
    used, which ones it flagged as stale, and what the transition rule
    is.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from aiyykf.knowledge.answer import _resolve_as_of, _version_context
from aiyykf.knowledge.corpus import DocumentMeta
from aiyykf.knowledge.versions import resolve_applicable


def _doc(doc_id: str, version: str, effective_range: str, transition: str = "") -> DocumentMeta:
    return DocumentMeta(
        doc_id=doc_id,
        version=version,
        title=f"{doc_id} {version}",
        category="leave",
        status="active",
        effective_range=effective_range,
        applicability_event="员工请假",
        read_scopes=("CN-ALL",),
        content_hash="h",
        source_path="<memory>",
        body="病假需要提交病假单。\n",
        transition_rule=transition,
    )


# ---------------------------------------------------------------------------
# resolving the date
# ---------------------------------------------------------------------------


def test_no_as_of_means_today() -> None:
    """「现在的制度是什么」问的是**今天**生效的那一版。"""
    assert _resolve_as_of(None) == date.today()


def test_an_iso_date_resolves_to_itself() -> None:
    assert _resolve_as_of("2026-02-01") == date(2026, 2, 1)


def test_an_iso_datetime_resolves_to_its_date() -> None:
    assert _resolve_as_of("2026-02-01T10:30:00") == date(2026, 2, 1)


def test_a_datetime_object_resolves_to_its_date() -> None:
    assert _resolve_as_of(datetime(2026, 2, 1, 10, 30)) == date(2026, 2, 1)


def test_a_date_object_resolves_to_itself() -> None:
    assert _resolve_as_of(date(2026, 2, 1)) == date(2026, 2, 1)


def test_a_malformed_date_is_refused() -> None:
    """无法解析的日期必须报错 —— 默默当成今天会给出错的答案。"""
    with pytest.raises(ValueError):
        _resolve_as_of("不是日期")


# ---------------------------------------------------------------------------
# the version context
# ---------------------------------------------------------------------------


def test_the_context_declares_the_resolved_date() -> None:
    docs = [_doc("leave", "v1", "2026-01-01/")]
    ctx = _version_context(docs, date(2026, 2, 1), "员工请假")
    assert ctx["resolved_as_of"]


def test_the_context_lists_the_versions_it_used() -> None:
    docs = [_doc("leave", "v1", "2026-01-01/")]
    ctx = _version_context(docs, date(2026, 2, 1), "员工请假")
    assert isinstance(ctx["used_versions"], list)
    assert ctx["used_versions"]


def test_the_context_has_a_stale_refs_list() -> None:
    """即使这次没用到过期版本，这个字段也必须在 —— 读者要知道「没有」是什么。"""
    docs = [_doc("leave", "v1", "2026-01-01/")]
    ctx = _version_context(docs, date(2026, 2, 1), "员工请假")
    assert isinstance(ctx["stale_refs"], list)


def test_the_context_has_a_transition_notes_list() -> None:
    docs = [_doc("leave", "v1", "2026-01-01/")]
    ctx = _version_context(docs, date(2026, 2, 1), "员工请假")
    assert isinstance(ctx["transition_notes"], list)


def test_a_superseded_version_is_flagged_as_stale() -> None:
    """两版并存时，过期的那一版必须被标出来。"""
    docs = [
        _doc("leave", "v1", "2026-01-01/2026-03-31"),
        _doc("leave", "v2", "2026-04-01/"),
    ]
    ctx = _version_context(docs, date(2026, 6, 1), "员工请假")
    assert ctx["used_versions"]
    assert ctx["stale_refs"], "过期版本必须被标出来"


def test_the_current_version_is_not_flagged_as_stale() -> None:
    docs = [
        _doc("leave", "v1", "2026-01-01/2026-03-31"),
        _doc("leave", "v2", "2026-04-01/"),
    ]
    ctx = _version_context(docs, date(2026, 6, 1), "员工请假")
    used = {v.get("version") for v in ctx["used_versions"]}
    stale = {v.get("version") for v in ctx["stale_refs"]}
    assert "v2" in used
    assert "v2" not in stale


def test_the_transition_rule_is_surfaced() -> None:
    """版本切换的规则要能被读者看到 —— 凭什么这版生效、那版失效。"""
    docs = [
        _doc("leave", "v1", "2026-01-01/2026-03-31", "旧版于 2026-03-31 失效"),
        _doc("leave", "v2", "2026-04-01/", "新版于 2026-04-01 生效"),
    ]
    ctx = _version_context(docs, date(2026, 6, 1), "员工请假")
    assert ctx["transition_notes"]


# ---------------------------------------------------------------------------
# version resolution
# ---------------------------------------------------------------------------


def test_only_the_applicable_version_is_returned() -> None:
    """问 6 月，只能拿到 6 月生效的那一版。"""
    docs = [
        _doc("leave", "v1", "2026-01-01/2026-03-31"),
        _doc("leave", "v2", "2026-04-01/"),
    ]
    applicable = resolve_applicable(docs, date(2026, 6, 1), "员工请假")
    versions = {v.doc.version for v in applicable}
    assert versions == {"v2"}


def test_the_version_before_the_chain_is_resolved_by_its_own_date() -> None:
    docs = [
        _doc("leave", "v1", "2026-01-01/2026-03-31"),
        _doc("leave", "v2", "2026-04-01/"),
    ]
    applicable = resolve_applicable(docs, date(2026, 2, 1), "员工请假")
    versions = {v.doc.version for v in applicable}
    assert versions == {"v1"}
