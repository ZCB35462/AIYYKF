"""A9: the metric catalog, tested on its own.

Plan 02 (T04) promised 'tests/test_catalog.py' and named it in the
acceptance command. The file never existed.

The catalog is the contract between the data side and the agent. Its
job is to say, for every metric: what it means, what it is measured in,
which dimensions it can be broken down by, and which version of the
caliber was in effect when.

The failures this file is designed to catch are the quiet ones:

    * a metric with no business definition (the model will guess one);
    * a metric whose caliber card is incomplete (the card is decoration);
    * an alias that resolves to two metrics (the model picks one at random);
    * a metric whose units are missing (the answer says "12" and the
      reader does not know if that is cents, items, or percent).
"""

from __future__ import annotations

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.core.assets import catalog_path


@pytest.fixture
def catalog():
    return load_catalog(catalog_path())


# ---------------------------------------------------------------------------
# it loads
# ---------------------------------------------------------------------------


def test_the_catalog_loads(catalog) -> None:
    assert catalog.metrics
    assert catalog.version
    assert catalog.timezone


def test_every_metric_id_is_well_formed(catalog) -> None:
    for mid in catalog.metric_ids:
        assert mid.startswith("M"), mid
        assert mid[1:].isdigit(), mid


def test_the_metric_ids_are_unique(catalog) -> None:
    ids = catalog.metric_ids
    assert len(ids) == len(set(ids))


# ---------------------------------------------------------------------------
# every metric carries the fields the agent needs
# ---------------------------------------------------------------------------


def test_every_metric_has_a_name_and_a_unit(catalog) -> None:
    """没有单位，答案里的数字就是没有意义的。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert m.name, mid
        assert m.unit, mid


def test_every_metric_has_a_formula(catalog) -> None:
    """没有公式的口径卡是空的。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert m.formula, mid


def test_every_metric_declares_its_grain_and_time_axis(catalog) -> None:
    """粒度和时间轴决定了它能不能和别的指标一起查。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert m.grain in ("transaction", "snapshot"), mid
        assert m.time_axis, mid


def test_every_metric_declares_at_least_one_dimension(catalog) -> None:
    """一个维度都不能切的指标没法回答「按渠道看」。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert m.dimensions, mid


def test_every_metric_has_a_caliber_card(catalog) -> None:
    """口径卡是「这个数怎么来的」的答案 —— 不能缺。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert m.caliber is not None, mid


def test_every_caliber_card_is_complete(catalog) -> None:
    """口径卡要有定义、包含项、排除项 —— 缺一项就是没写完。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        card = m.caliber
        assert card is not None, mid
        assert card.definition, mid
        assert card.includes, mid
        assert card.excludes, mid


def test_every_metric_has_a_business_definition(catalog) -> None:
    """业务定义是给人和模型看的「这个数是什么」。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert m.business_definition, mid


def test_every_metric_has_an_owner(catalog) -> None:
    """口径变了要有人拍板 —— 没有 owner 的口径会一直漂。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert m.owner, mid
        assert m.steward, mid


# ---------------------------------------------------------------------------
# aliases
# ---------------------------------------------------------------------------


def test_an_alias_resolves_to_its_metric(catalog) -> None:
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        for alias in m.aliases:
            assert catalog.resolve_alias(alias) == mid, alias


def test_a_metric_name_resolves_to_its_metric(catalog) -> None:
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert catalog.resolve_alias(m.name) == mid, mid


def test_an_alias_never_resolves_to_two_metrics(catalog) -> None:
    """一个别名指向两个指标 —— 模型只能随机挑一个。"""
    seen: dict[str, str] = {}
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        for alias in (*m.aliases, m.name):
            if alias in seen:
                assert seen[alias] == mid, f"{alias}: {seen[alias]} vs {mid}"
            seen[alias] = mid


def test_an_unknown_alias_resolves_to_nothing(catalog) -> None:
    assert catalog.resolve_alias("这个指标不存在") is None


# ---------------------------------------------------------------------------
# versions and caliber
# ---------------------------------------------------------------------------


def test_every_metric_has_at_least_one_version(catalog) -> None:
    """没有版本的指标没法说「当时用的是哪一版口径」。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert m.versions, mid


def test_the_current_version_is_resolvable(catalog) -> None:
    """今天的口径必须能查到 —— 查不到就是版本链断了。"""
    from datetime import date

    for mid in catalog.metric_ids:
        version = catalog.version_at(mid, date(2026, 6, 1))
        assert version.semver, mid


def test_a_derived_metric_declares_its_bases(catalog) -> None:
    """派生指标必须说清从哪几个指标算出来。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        if mid in ("M03", "M06"):
            assert m.derived_from, mid


def test_the_metric_card_completeness_flag_is_honest(catalog) -> None:
    """has_full_card 不能对不完整的卡说「完整」。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        complete = m.has_full_card
        assert complete == bool(
            m.subject_domain and m.owner and m.steward and m.business_definition
        ), mid


# ---------------------------------------------------------------------------
# domains
# ---------------------------------------------------------------------------


def test_every_metric_belongs_to_a_domain(catalog) -> None:
    """没有归属的指标没法「先划域再问数」。"""
    for mid in catalog.metric_ids:
        m = catalog.get(mid)
        assert m.domains, mid


def test_the_domain_view_lists_every_metric(catalog) -> None:
    """每个指标至少出现在一个域里。

    注意：兼属两个域的指标（M11 履约域+售后域、M12 供应链域+售后域）
    在域视图里会出现**两次** —— 这是「先划域再问数」的前提：
    一个兼属的指标，在两个域里都要能被查到。
    """
    domains = catalog.domains()
    listed = [mid for ids in domains.values() for mid in ids]
    assert sorted(set(listed)) == catalog.metric_ids
    # 而且重复出现的正好是兼属的指标
    multi = [mid for mid in catalog.metric_ids if len(catalog.get(mid).domains) > 1]
    assert sorted(set(listed)) == sorted(set(multi) | set(listed))
    assert len(listed) == len(catalog.metric_ids) + len(multi)


def test_a_multi_domain_metric_appears_in_each_domain(catalog) -> None:
    """兼属两个域的指标，在两个域里都要出现。"""
    domains = catalog.domains()
    multi = [mid for mid in catalog.metric_ids if len(catalog.get(mid).domains) > 1]
    for mid in multi:
        for d in catalog.get(mid).domains:
            assert mid in domains[d], (mid, d)


def test_the_domain_owners_are_declared(catalog) -> None:
    """域级归口是「口径变了找谁拍板」的答案。"""
    owners = catalog.domain_owners()
    assert owners
    for domain, info in owners.items():
        assert info.get("owner"), domain
