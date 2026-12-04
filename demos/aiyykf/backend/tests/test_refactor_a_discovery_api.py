import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.tools import make_list_metrics_tool, register_analysis_tools
from aiyykf.agents.registry import ToolRegistry
from aiyykf.core.assets import catalog_path
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccountStore, Identity
from aiyykf.core.settings import Budget, Settings
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.main import create_app


@pytest.fixture
def setup(tmp_path):
    db = generate(GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"), tmp_path / "data").database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    app = create_app(Settings.for_test(tmp_path, dependencies_ready=True), account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "retail-demo-v1"
    client = TestClient(app)
    csrf = client.post("/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}).json()["csrf_token"]
    return client, db, csrf, store


def test_http_mcp_and_model_discover_the_same_metrics(setup):
    client, db, csrf, store = setup
    http = client.get("/api/analysis/catalog").json()
    expected = {"M01", "M02", "M03", "M04", "M06"}
    assert {m["metric_id"] for m in http["metrics"]} == expected
    rpc = client.post("/mcp", headers={"X-CSRF-Token": csrf}, json={"jsonrpc": "2.0", "id": 1,
        "method": "tools/call", "params": {"name": "list_metrics", "arguments": {}}}).json()
    assert {m["metric_id"] for m in json.loads(rpc["result"]["content"][0]["text"])} == expected
    domains = client.get("/api/analysis/semantic/domains").json()
    assert {m["metric_id"] for d in domains["domains"] for m in d["metrics"]} == expected
    assert "customer" not in http["dimensions"] and "sku" not in http["dimensions"]


def test_directory_rechecks_scope_and_dataset(setup):
    client, db, csrf, store = setup
    assert client.get("/api/analysis/catalog").json()["metrics"]
    with sqlite3.connect(db) as conn:
        conn.execute("DROP VIEW dm_cash")
    assert client.get("/api/analysis/catalog").json()["metrics"] == []


def test_tool_filter_fallback_never_restores_disabled_metrics():
    tool = make_list_metrics_tool(load_catalog(catalog_path()), available_metric_ids={"M01"}, supported_dimensions={"M01": ("region",)})
    assert [m["metric_id"] for m in tool("不存在的主题")["metrics"]] == ["M01"]


def test_missing_configured_dataset_is_reported_without_server_error(setup):
    client, db, csrf, store = setup
    del client.app.state.business_db_path
    response = client.get("/api/analysis/catalog")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DATASET_MISSING"


def test_online_model_tool_rechecks_dataset_on_every_call(setup):
    client, db, csrf, store = setup
    ctx = RequestContext(identity=Identity(user_id="east", capabilities=frozenset({"run_analysis"}), data_scopes=frozenset({"CN-EAST"})), release_id=None, trace_id="discovery", budget=Budget())
    registry = ToolRegistry()
    register_analysis_tools(registry, ctx=ctx, database_path=db, dataset_id="retail")
    assert registry._tools["list_metrics"].fn()["count"] == 5
    with sqlite3.connect(db) as conn:
        conn.execute("DROP VIEW dm_cash")
    assert registry._tools["list_metrics"].fn()["count"] == 0


def test_mcp_direct_request_cannot_enable_unavailable_metric(setup):
    client, db, csrf, store = setup
    response = client.post("/mcp", headers={"X-CSRF-Token": csrf}, json={"jsonrpc": "2.0", "id": 2,
        "method": "tools/call", "params": {"name": "query_metrics", "arguments": {
            "metric_ids": ["M15"], "as_of": "2026-02-28"}}}).json()
    assert response["result"]["isError"]


def test_business_responses_do_not_expose_sql_or_physical_lineage(setup):
    client, db, csrf, store = setup
    response = client.post("/api/analysis/query", headers={"X-CSRF-Token": csrf}, json={
        "metric_ids": ["M01"], "period": {"start": "2026-02-01", "end": "2026-03-01"}})
    assert response.status_code == 200
    assert response.json()["sql"] is None
    assert all(not p["serving_table"] for p in response.json()["data_products"])
    domains = client.get("/api/analysis/semantic/domains").json()
    assert all(m["lineage"] is None for d in domains["domains"] for m in d["metrics"])


def test_semantic_discovery_does_not_offer_unavailable_metric(setup):
    from aiyykf.analysis.semantic_registry import load_semantic_model
    from aiyykf.analysis.tools import make_asset_discovery_tool
    client, db, csrf, store = setup
    ctx = RequestContext(identity=Identity(user_id="all", capabilities=frozenset({"run_analysis"}), data_scopes=frozenset({"CN-ALL"})), release_id=None, trace_id="assets", budget=Budget())
    tool = make_asset_discovery_tool(ctx=ctx, semantic_model=load_semantic_model(), database_path=db)
    assert tool("支付成功金额")["candidates"]
    with sqlite3.connect(db) as conn:
        conn.execute("DROP VIEW dm_cash")
    assert tool("支付成功金额")["candidates"] == []


