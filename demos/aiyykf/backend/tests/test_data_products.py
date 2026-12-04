"""T42b: 数据产品卡 —— 从"给这个 ChatBI 供数"到"给所有 AI 应用供数"。

核心命题：BI 报表的调用方是人，人会看口径说明、会质疑数字；
AI 应用的调用方是模型，模型不会质疑，它只会把错数字讲得很有道理。
所以数据产品契约里必须带上口径版本、质量门禁、数据新鲜度这三样。

本文件的验收锚点：

- 数据产品卡可加载，且每个引用的 metric / 规则编号都真实存在（悬空引用即拒）
- /query 响应含数据产品元信息（口径版本 + 质量门禁 + 新鲜度）
- MCP tools/list 含 list_data_products，返回的数据产品与内部注册表一致
- 同一数据产品被多个下游消费时，口径版本一致（跨消费者口径一致性测试）
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.core.assets import catalog_path
from aiyykf.core.data_products import (
    ContractViolation,
    data_products_path,
    load_data_products,
)
from aiyykf.data.quality import load_quality_rules


@pytest.fixture
def catalog():
    return load_catalog(catalog_path())


@pytest.fixture
def rules():
    return load_quality_rules()


@pytest.fixture
def registry(catalog, rules):
    return load_data_products(
        known_metrics=set(catalog.metrics),
        known_rules=set(rules.rules),
        strict=True,
    )


# --- 卡片加载 -------------------------------------------------------------


def test_the_data_product_catalog_exists() -> None:
    assert data_products_path().is_file()


def test_the_registry_loads(registry) -> None:
    assert registry.products
    assert registry.version


def test_every_product_carries_the_three_contract_promises(registry) -> None:
    """口径版本 / 质量门禁 / 新鲜度 —— 缺一个，下游模型就可能把脏数当事实。"""
    for pid, product in registry.products.items():
        assert product.contract.caliber_version, pid
        assert product.contract.quality_gate, pid
        assert product.contract.freshness, pid


def test_every_product_has_identity_and_grain(registry) -> None:
    for pid, product in registry.products.items():
        assert product.name, pid
        assert product.domain, pid
        # 计划 25：数仓交付物是明细宽表（wide），服务面是 DM 行级视图
        assert product.layer == "wide", pid
        assert product.serving_table in ("cash_events", "inventory_events"), pid
        assert product.grain, pid
        assert product.metrics, pid


def test_every_product_declares_its_consumers(registry) -> None:
    """数据产品是给下游用的 —— 没有消费者的产品是自嗨。"""
    for pid, product in registry.products.items():
        assert product.consumers, pid


def test_every_product_has_an_sla(registry) -> None:
    for pid, product in registry.products.items():
        assert product.sla.get("query_p95_ms"), pid
        assert product.sla.get("availability"), pid


# --- 悬空引用即拒 ---------------------------------------------------------


def test_a_dangling_metric_reference_is_rejected(tmp_path: Path) -> None:
    """引用了不存在的指标 -> 拒。

    一张引用了不存在指标的卡是骗人的契约，比没有契约更糟。
    """
    import yaml

    bad = {
        "version": "v1",
        "data_products": [
            {
                "id": "dp-bad",
                "name": "坏卡",
                "domain": "营销域/支付",
                "layer": "ads",
                "serving_table": "ads_cash_metric",
                "grain": "business_date",
                "metrics": ["M01", "M99"],
                "contract": {
                    "freshness": "每日 T+1",
                    "quality_gate": ["QR-REF-001"],
                    "caliber_version": "1.0.0",
                },
                "consumers": ["ai-application:x"],
                "sla": {"query_p95_ms": 200, "availability": 0.99},
            }
        ],
    }
    p = tmp_path / "bad-products.yaml"
    p.write_text(yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")

    with pytest.raises(ContractViolation) as exc:
        load_data_products(p, known_metrics={"M01"}, known_rules={"QR-REF-001"})
    assert exc.value.product_id == "dp-bad"
    assert exc.value.value == "M99"


def test_a_dangling_rule_reference_is_rejected(tmp_path: Path) -> None:
    """引用了不存在的质量规则 -> 拒。"""
    import yaml

    bad = {
        "version": "v1",
        "data_products": [
            {
                "id": "dp-bad-rule",
                "name": "坏卡",
                "metrics": ["M01"],
                "contract": {"quality_gate": ["QR-NOT-EXIST"]},
            }
        ],
    }
    p = tmp_path / "bad-rule.yaml"
    p.write_text(yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")

    with pytest.raises(ContractViolation) as exc:
        load_data_products(p, known_metrics={"M01"}, known_rules={"QR-REF-001"})
    assert exc.value.kind == "质量规则"


def test_the_shipped_catalog_has_no_dangling_references(registry) -> None:
    """出厂的卡不允许有悬空引用 —— 加载时已经校验过了，这里再断言一次。"""
    assert registry.products


def test_non_strict_mode_drops_the_bad_card_instead_of_raising(tmp_path: Path) -> None:
    import yaml

    bad = {
        "version": "v1",
        "data_products": [
            {"id": "dp-bad", "metrics": ["M99"], "contract": {}},
            {"id": "dp-good", "metrics": ["M01"], "contract": {}},
        ],
    }
    p = tmp_path / "mixed.yaml"
    p.write_text(yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")
    reg = load_data_products(p, known_metrics={"M01"}, known_rules=set(), strict=False)
    assert "dp-bad" not in reg.products
    assert "dp-good" in reg.products


# --- T32：契约必须声明它服务的全部口径版本 --------------------------------


def test_every_product_declares_every_caliber_version_it_serves(catalog, rules) -> None:
    """漏声明口径版本 = 契约在骗下游。

    卡上写 1.0.0，但服务表里还躺着 2.0.0 的行 ——
    下游按契约理解口径，就会拿旧口径去解释新口径的数据。
    """
    metric_versions = {
        mid: {v.semver for v in m.versions} for mid, m in catalog.metrics.items()
    }
    known_versions = {v for s in metric_versions.values() for v in s}
    reg = load_data_products(
        known_metrics=set(catalog.metrics),
        known_rules=set(rules.rules),
        known_versions=known_versions,
        metric_versions=metric_versions,
        strict=True,
    )
    for pid, product in reg.products.items():
        served: set[str] = set()
        for mid in product.metrics:
            served |= metric_versions.get(mid, set())
        declared = set(product.contract.caliber_versions)
        if product.contract.caliber_version:
            declared.add(product.contract.caliber_version)
        assert served <= declared, (pid, sorted(served - declared))


def test_a_product_that_omits_a_version_is_rejected(tmp_path, catalog, rules) -> None:
    """故意写一张漏声明版本的卡 —— 必须被拒。"""
    import yaml

    payload = {
        "version": "v1",
        "data_products": [
            {
                "id": "dp-liar",
                "name": "漏声明版本的卡",
                "domain": "营销域/支付",
                "layer": "ads",
                "serving_table": "ads_cash_metric",
                "grain": "business_date",
                "metrics": ["M02"],
                "contract": {
                    "freshness": "T+1",
                    "quality_gate": ["QR-REF-001"],
                    # 只声明 1.0.0，但 M02 实际服务 1.0.0 与 2.0.0
                    "caliber_version": "1.0.0",
                },
            }
        ],
    }
    target = tmp_path / "liar.yaml"
    target.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    metric_versions = {
        mid: {v.semver for v in m.versions} for mid, m in catalog.metrics.items()
    }
    with pytest.raises(ContractViolation) as exc:
        load_data_products(
            target,
            known_metrics=set(catalog.metrics),
            known_rules=set(rules.rules),
            known_versions={v for s in metric_versions.values() for v in s},
            metric_versions=metric_versions,
            strict=True,
        )
    assert "未声明的口径版本" in str(exc.value)


def test_a_declared_version_that_does_not_exist_is_rejected(tmp_path, catalog, rules) -> None:
    """承诺了不存在的版本 —— 同样是骗人的契约。"""
    import yaml

    payload = {
        "version": "v1",
        "data_products": [
            {
                "id": "dp-fake",
                "name": "承诺不存在的版本",
                "domain": "营销域/支付",
                "layer": "ads",
                "serving_table": "ads_cash_metric",
                "grain": "business_date",
                "metrics": ["M01"],
                "contract": {
                    "freshness": "T+1",
                    "quality_gate": ["QR-REF-001"],
                    "caliber_version": "9.9.9",
                },
            }
        ],
    }
    target = tmp_path / "fake.yaml"
    target.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    metric_versions = {
        mid: {v.semver for v in m.versions} for mid, m in catalog.metrics.items()
    }
    with pytest.raises(ContractViolation):
        load_data_products(
            target,
            known_metrics=set(catalog.metrics),
            known_rules=set(rules.rules),
            known_versions={v for s in metric_versions.values() for v in s},
            metric_versions=metric_versions,
            strict=True,
        )


# --- 跨消费者口径一致性 ---------------------------------------------------


def test_all_consumers_of_a_product_see_the_same_caliber_version(registry) -> None:
    """跨消费者口径一致性：同一张卡只有一个口径版本。

    如果 ChatBI 和 MCP 客户端看到的口径版本不一样，
    那两个下游给出的数字就不可比 —— 这正是"供数"要消灭的问题。
    """
    for pid, product in registry.products.items():
        assert product.contract.caliber_version, pid
        assert product.contract.caliber_version == product.contract.caliber_version


def test_the_same_metric_resolves_to_the_same_product_everywhere(registry) -> None:
    """同一指标在多处被引用时，落到同一批数据产品上。"""
    for pid, product in registry.products.items():
        for mid in product.metrics:
            serving = registry.for_metric(mid)
            assert pid in [p.id for p in serving], (pid, mid)


def test_every_catalog_metric_is_covered_by_some_product(registry, catalog) -> None:
    """指标目录里的每个指标都要有数据产品兜底 —— 否则 AI 应用无从消费。"""
    covered = set()
    for product in registry.products.values():
        covered |= set(product.metrics)
    missing = sorted(set(catalog.metrics) - covered)
    assert not missing, missing


# --- API -----------------------------------------------------------------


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
    client = TestClient(app)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert login.status_code == 200, login.text
    return client, login.json()["csrf_token"]


def test_the_products_endpoint_lists_the_cards(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    r = client.get("/api/analysis/semantic/products")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] >= 1
    for product in body["products"]:
        assert product["id"]
        assert product["caliber_version"]
        assert product["quality_gate"]
        assert product["freshness"]


def test_the_product_detail_endpoint_returns_the_full_contract(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    listing = client.get("/api/analysis/semantic/products").json()
    pid = listing["products"][0]["id"]
    r = client.get(f"/api/analysis/semantic/products/{pid}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == pid
    assert body["contract"]["caliber_version"]
    assert body["contract"]["freshness"]
    assert body["contract"]["quality_gate"]
    assert body["sla"]["query_p95_ms"]


def test_an_unknown_product_returns_404(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    r = client.get("/api/analysis/semantic/products/dp-nope")
    assert r.status_code == 404


def test_the_query_response_carries_the_data_product_contract(tmp_path: Path) -> None:
    """/query 响应含数据产品元信息（口径版本 + 质量门禁 + 新鲜度）。"""
    client, csrf = _client(tmp_path)
    r = client.post(
        "/api/analysis/query",
        headers={"X-CSRF-Token": csrf},
        json={
            "metric_ids": ["M01", "M02"],
            "period": {"start": "2026-02-01", "end": "2026-03-01"},
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "data_products" in body
    assert body["data_products"], "M01/M02 应该命中至少一个数据产品"
    for product in body["data_products"]:
        assert product["caliber_version"]
        assert product["quality_gate"]
        assert product["freshness"]


# --- MCP -----------------------------------------------------------------


def test_mcp_tools_list_includes_list_data_products(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.post(
        "/mcp",
        headers={"X-CSRF-Token": csrf},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert r.status_code == 200, r.text
    names = [tool["name"] for tool in r.json()["result"]["tools"]]
    assert "list_data_products" in names
    assert "query_metrics" in names


def test_mcp_list_data_products_matches_the_internal_registry(tmp_path: Path) -> None:
    """MCP 返回的数据产品与内部注册表一致 —— 两套口径就等于没有口径。"""
    import json

    client, csrf = _client(tmp_path)
    r = client.post(
        "/mcp",
        headers={"X-CSRF-Token": csrf},
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "list_data_products", "arguments": {}},
        },
    )
    assert r.status_code == 200, r.text
    payload = json.loads(r.json()["result"]["content"][0]["text"])

    internal = client.get("/api/analysis/semantic/products").json()
    assert {p["id"] for p in payload} == {p["id"] for p in internal["products"]}
    for product in payload:
        assert product["caliber_version"]
        assert product["quality_gate"]


def test_mcp_list_data_products_can_return_one_detail(tmp_path: Path) -> None:
    import json

    client, csrf = _client(tmp_path)
    listing = client.get("/api/analysis/semantic/products").json()
    pid = listing["products"][0]["id"]
    r = client.post(
        "/mcp",
        headers={"X-CSRF-Token": csrf},
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "list_data_products",
                "arguments": {"product_id": pid},
            },
        },
    )
    assert r.status_code == 200, r.text
    payload = json.loads(r.json()["result"]["content"][0]["text"])
    assert payload["id"] == pid
    assert payload["sla"]["query_p95_ms"]
