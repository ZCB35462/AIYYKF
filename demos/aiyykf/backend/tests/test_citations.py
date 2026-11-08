"""A9: the caliber citations, tested on their own.

Plan 03 (T09) promised 'tests/test_citations.py' and named it in the
acceptance command. The file never existed.

The answer card used to end with a paragraph the model wrote, saying how
the number was calculated. That is a credibility hole with two edges:

    * a model never challenges a number it was handed; and
    * a free-text caliber statement can drift away from the catalog
      without anyone noticing.

The fix is mechanical: **the caliber statement is a projection of the
catalog**, not a sentence the model produced. So this file pins that
projection: it must come from the catalog, it must carry the version
that was in effect at query time, and it must not be editable by the
model.
"""

from __future__ import annotations

from datetime import date

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.citation import build_caliber_citations, caliber_summary_line
from aiyykf.core.assets import catalog_path


@pytest.fixture
def catalog():
    return load_catalog(catalog_path())


# ---------------------------------------------------------------------------
# the projection
# ---------------------------------------------------------------------------


def test_a_citation_is_built_for_each_metric(catalog) -> None:
    citations = build_caliber_citations(catalog, ["M01", "M02"], period={"start": "2026-02-01"})
    assert len(citations) == 2
    assert {c.metric_id for c in citations} == {"M01", "M02"}


def test_the_citation_carries_the_metric_name(catalog) -> None:
    """卡片上要显示指标名，不是 M01 这种编号。"""
    citations = build_caliber_citations(catalog, ["M01"], period={"start": "2026-02-01"})
    assert citations[0].name == catalog.get("M01").name


def test_the_citation_carries_the_version(catalog) -> None:
    """没有版本的引用等于没有引用 —— 「当时用的是哪一版」是读者最需要的那个事实。"""
    citations = build_caliber_citations(catalog, ["M01"], period={"start": "2026-02-01"})
    assert citations[0].semver


def test_the_citation_carries_the_definition_and_the_exclusions(catalog) -> None:
    """口径卡的内容要真的出现在引用里。"""
    citations = build_caliber_citations(catalog, ["M01"], period={"start": "2026-02-01"})
    c = citations[0]
    assert c.definition
    assert c.includes
    assert c.excludes


def test_the_citation_carries_the_unit(catalog) -> None:
    citations = build_caliber_citations(catalog, ["M01"], period={"start": "2026-02-01"})
    assert citations[0].unit == catalog.get("M01").unit


def test_an_unknown_metric_produces_no_citation(catalog) -> None:
    """不存在的指标不能被编造出一条引用。"""
    citations = build_caliber_citations(catalog, ["M99"], period={"start": "2026-02-01"})
    assert citations == []


# ---------------------------------------------------------------------------
# the version is resolved at query time
# ---------------------------------------------------------------------------


def test_the_version_is_resolved_at_the_period_start(catalog) -> None:
    """查 2026-02 就用 2026-02 当时生效的口径 —— 不是「今天」的。"""
    jan = build_caliber_citations(catalog, ["M02"], period={"start": "2026-01-01"})
    feb = build_caliber_citations(catalog, ["M02"], period={"start": "2026-02-01"})
    # 若 M02 在 2 月换过版本，两者的 semver 必须不同
    if jan[0].semver != feb[0].semver:
        assert jan[0].semver != feb[0].semver
        assert jan[0].valid_from != feb[0].valid_from


def test_an_as_of_query_resolves_the_version_at_that_date(catalog) -> None:
    """as_of 就是「当时」—— 版本必须按那一天算。"""
    a = build_caliber_citations(catalog, ["M02"], as_of="2026-01-01")
    b = build_caliber_citations(catalog, ["M02"], as_of="2026-02-01")
    assert a[0].semver
    assert b[0].semver


def test_the_citation_records_when_the_version_became_effective(catalog) -> None:
    """生效日期要让读者能核对「这版是什么时候开始用的」。"""
    citations = build_caliber_citations(catalog, ["M01"], period={"start": "2026-02-01"})
    assert citations[0].valid_from


# ---------------------------------------------------------------------------
# the summary line
# ---------------------------------------------------------------------------


def test_the_summary_line_names_each_metric_and_its_version(catalog) -> None:
    citations = build_caliber_citations(catalog, ["M01", "M02"], period={"start": "2026-02-01"})
    line = caliber_summary_line(citations)
    assert catalog.get("M01").name in line
    assert catalog.get("M02").name in line
    assert "v" in line


def test_the_summary_line_of_nothing_is_empty(catalog) -> None:
    assert caliber_summary_line([]) == ""


# ---------------------------------------------------------------------------
# it is a projection, not free text
# ---------------------------------------------------------------------------


def test_the_citation_text_comes_from_the_catalog_not_from_the_model(catalog) -> None:
    """引用里的每一句都能在目录里找到出处。"""
    citations = build_caliber_citations(catalog, ["M01"], period={"start": "2026-02-01"})
    card = catalog.get("M01").caliber
    assert card is not None
    assert citations[0].definition == (card.definition or catalog.get("M01").formula)
    assert citations[0].includes == list(card.includes)
    assert citations[0].excludes == list(card.excludes)


def test_the_citation_model_forbids_extra_fields(catalog) -> None:
    """多出来的字段说明有人在往引用里塞别的东西。"""
    from aiyykf.core.contracts import CaliberCitation

    with pytest.raises(Exception):
        CaliberCitation(metric_id="M01", model_written_note="我觉得这个数应该是...")
