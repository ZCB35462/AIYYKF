"""T41: 指标口径卡 —— 指标不是字段，是资产。

改造前，指标目录只有 name/grain/time_axis/unit/formula/dimensions/aliases/state，
没有主题域、没有归口、没有纳入排除、没有血缘。

本文件的验收锚点：

- 21 个指标全部有完整口径卡（caliber.includes/excludes 非空）
- 旧格式 YAML 仍能加载（向后兼容）
- 主题域视图可用，兼属域的归口不被主域指标带偏
- 血缘链的终点必须是 ADS 应用层（口径唯一出口）
- 口径卡片能回答"谁定的口径"
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from aiyykf.analysis.catalog import load_catalog


@pytest.fixture
def catalog():
    from aiyykf.core.assets import catalog_path

    return load_catalog(catalog_path())


# --- 完整性 ---------------------------------------------------------------


def test_every_metric_has_a_complete_caliber_card(catalog) -> None:
    """21 个指标全部有完整口径卡。"""
    assert len(catalog.metrics) == 21
    incomplete = [m.metric_id for m in catalog.metrics.values() if not m.has_full_card]
    assert not incomplete, f"口径卡不完整: {incomplete}"


def test_every_metric_declares_its_subject_domain(catalog) -> None:
    for m in catalog.metrics.values():
        assert m.subject_domain, m.metric_id
        assert m.owner, m.metric_id
        assert m.steward, m.metric_id
        assert m.business_definition, m.metric_id


def test_includes_and_excludes_are_both_non_empty(catalog) -> None:
    """只说"算进来什么"不说"不算什么"的口径卡没有用 —— 争议都出在排除项。"""
    for m in catalog.metrics.values():
        assert m.caliber is not None, m.metric_id
        assert len(m.caliber.includes) >= 2, f"{m.metric_id} 纳入项太少"
        assert len(m.caliber.excludes) >= 2, f"{m.metric_id} 排除项太少"


def test_each_metric_declares_a_unit_and_a_dedup_rule(catalog) -> None:
    for m in catalog.metrics.values():
        assert m.caliber.unit, m.metric_id
        assert m.caliber.grain_note, m.metric_id
        assert m.caliber.dedup_rule, m.metric_id


# --- 主题域 ---------------------------------------------------------------


def test_the_catalog_has_five_business_domains(catalog) -> None:
    """主题域划分对齐真实业务域，让 demo 有业务结构而不只是字段表。"""
    domains = catalog.domains()
    assert len(domains) == 5, sorted(domains)
    for expected in ("营销域/支付", "供应链域/采购", "履约域", "库存域", "售后域"):
        assert expected in domains, expected


def test_every_metric_belongs_to_at_least_one_domain(catalog) -> None:
    for m in catalog.metrics.values():
        assert m.domains, m.metric_id


def test_a_metric_can_belong_to_multiple_domains(catalog) -> None:
    """M11 既属履约域也属售后域 —— 兼属是业务现实。"""
    m11 = catalog.get("M11")
    assert "履约域" in m11.domains
    assert "售后域" in m11.domains


def test_the_domain_view_is_stable_and_sorted(catalog) -> None:
    domains = catalog.domains()
    for domain, metric_ids in domains.items():
        assert metric_ids == sorted(metric_ids), domain


def test_every_domain_has_an_owner_and_a_steward(catalog) -> None:
    """口径变了找谁拍板 —— 这是治理的最小可交付。"""
    owners = catalog.domain_owners()
    for domain in catalog.domains():
        gov = owners[domain]
        assert gov["owner"], domain
        assert gov["steward"], domain
        assert int(gov["metric_count"]) > 0, domain


def test_a_cross_domain_metric_does_not_steal_the_domain_owner(catalog) -> None:
    """兼属域的归口必须独立，不能被主域指标带偏。

    M11 主域是履约域、兼属售后域。若归口从指标推导，售后域会显示成
    履约数据组 —— 这在治理上是错的（售后域归售后组）。
    """
    owners = catalog.domain_owners()
    assert owners["履约域"]["owner"] != owners["售后域"]["owner"]
    assert "售后" in owners["售后域"]["owner"]


# --- 血缘 -----------------------------------------------------------------


def test_every_metric_declares_lineage(catalog) -> None:
    for m in catalog.metrics.values():
        assert m.lineage is not None, m.metric_id
        assert m.lineage.source_tables, m.metric_id
        assert m.lineage.fact_table, m.metric_id


def test_the_lineage_ends_at_the_dm_view(catalog) -> None:
    """血缘终点必须是 dm_ 发布视图 —— 口径唯一出口。

    如果某个指标的血缘终点不是发布视图，说明它的口径还在别处算，
    两套真相没有被收口。
    """
    for m in catalog.metrics.values():
        assert m.lineage.serving_table.startswith("dm_"), (
            f"{m.metric_id} 的血缘终点是 {m.lineage.serving_table}"
        )


def test_the_lineage_runs_source_to_served_view(catalog) -> None:
    """血缘链必须完整覆盖「明细宽表 → 发布视图」。"""
    for m in catalog.metrics.values():
        lin = m.lineage
        assert any(t in ("cash_events", "inventory_events") for t in lin.source_tables), m.metric_id
        assert lin.fact_table in ("cash_events", "inventory_events"), m.metric_id
        assert lin.serving_table.startswith("dm_"), m.metric_id


# --- 刷新与上游 -----------------------------------------------------------


def test_every_metric_declares_refresh_and_upstream(catalog) -> None:
    for m in catalog.metrics.values():
        assert m.refresh, m.metric_id
        assert m.upstream_systems, m.metric_id


# --- 向后兼容 -------------------------------------------------------------


def test_a_legacy_catalog_without_cards_still_loads(tmp_path: Path) -> None:
    """旧格式 YAML（没有口径卡字段）仍能加载 —— 字段全带默认值。"""
    legacy = {
        "version": "v0",
        "timezone": "Asia/Shanghai",
        "metrics": {
            "M01": {
                "name": "支付成功金额",
                "grain": "transaction",
                "time_axis": "payment",
                "unit": "cent",
                "formula": "支付事件成功金额合计（分/100）",
                "dimensions": ["region"],
                "aliases": ["销售额"],
            },
        },
        "dimensions": {"region": {"type": "enum"}},
    }
    p = tmp_path / "legacy.yaml"
    p.write_text(yaml.safe_dump(legacy, allow_unicode=True), encoding="utf-8")

    cat = load_catalog(p)
    m = cat.get("M01")
    assert m.name == "支付成功金额"
    assert m.formula
    # 新字段为空而不是报错
    assert m.subject_domain == ""
    assert m.caliber is None
    assert m.lineage is None
    assert not m.has_full_card
    # 旧目录没有域，返回空字典而不是崩
    assert cat.domains() == {}
    assert cat.domain_owners() == {}


def test_a_legacy_catalog_keeps_working_for_alias_resolution(tmp_path: Path) -> None:
    legacy = {
        "version": "v0",
        "metrics": {
            "M01": {
                "name": "支付成功金额",
                "grain": "transaction",
                "time_axis": "payment",
                "unit": "cent",
                "formula": "x",
                "dimensions": [],
                "aliases": ["销售额"],
            },
        },
    }
    p = tmp_path / "legacy2.yaml"
    p.write_text(yaml.safe_dump(legacy, allow_unicode=True), encoding="utf-8")
    cat = load_catalog(p)
    assert cat.resolve_alias("销售额") == "M01"
    assert cat.resolve_alias("支付成功金额") == "M01"
    assert cat.resolve_alias("不存在") is None


# --- /api/semantic/domains -------------------------------------------------


def _client(tmp_path: Path):
    from fastapi.testclient import TestClient

    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.data.fixtures import build_fixture
    from aiyykf.main import create_app

    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-ALL' WHERE user_id='ops_east'")
    conn.commit()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    return TestClient(app)


def test_semantic_domains_endpoint_returns_the_domain_view(tmp_path: Path) -> None:
    client = _client(tmp_path)
    r = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert r.status_code == 200

    resp = client.get("/api/analysis/semantic/domains")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["metric_count"] == 5
    domains = {d["domain"]: d for d in body["domains"]}
    assert {m["metric_id"] for d in domains.values() for m in d["metrics"]} == {"M01", "M02", "M03", "M04", "M06"}
    for domain, d in domains.items():
        assert d["owner"], domain
        assert d["steward"], domain
        assert d["metric_count"] == len(d["metrics"])
        for m in d["metrics"]:
            assert m["metric_id"]
            assert m["name"]
            assert m["caliber"] is not None
            assert m["caliber"]["includes"]
            assert m["caliber"]["excludes"]
            assert m["lineage"] is None  # Technical lineage is not a business response.


def test_semantic_domains_requires_auth(tmp_path: Path) -> None:
    client = _client(tmp_path)
    r = client.get("/api/analysis/semantic/domains")
    assert r.status_code in (401, 403)
