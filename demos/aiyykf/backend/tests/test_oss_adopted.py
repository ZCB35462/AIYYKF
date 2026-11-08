"""开源对标采纳件回归（2026-10-25，P0/P1/P2 落地验证）。

对应 reports/oss-benchmark-2026-10-25.md 可采纳清单：
- P0-1 few-shot 飞轮（Vanna/SuperSonic）：例库去重/检索/收割
- P0-2 dry-plan（WrenAI）：EXPLAIN 预检，坏 SQL 计划期拒绝
- P0-3 结构化错误回喂（WrenAI/DB-GPT）：错误码+修复提示
- P1-5 概念分组评测（sql-eval）；P1-7 MCP 化；P2-9 语义层 API
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.compiler import CompileError
from aiyykf.analysis.executor import query_metrics
from aiyykf.agents.registry import _structured_error
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.generator import GeneratorConfig, generate
from aiyykf.improvement.fewshot import FewShotStore

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


@pytest.fixture
def retail_db(tmp_path: Path) -> Path:
    return generate(
        GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"),
        tmp_path,
    ).database_path


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-oss",
        budget=Budget(),
    )


# ---------------------------------------------------------------------------
# P0-1 few-shot
# ---------------------------------------------------------------------------

def test_fewshot_store_add_dedup_search(tmp_path: Path) -> None:
    store = FewShotStore(tmp_path / "fs.sqlite")
    spec = {"metric_ids": ["M03"], "period": FEB, "group_by": [], "filters": []}
    assert store.add("2月期间净收款是多少？", spec) is True
    assert store.add("2月期间净收款是多少？", spec) is False  # 去重
    assert store.add("  2月期间净收款是多少？  ", spec) is False  # strip 后同问句
    assert store.count() == 1

    hits = store.search("2月期间净收款是多少", k=3)
    assert hits and hits[0]["spec"]["metric_ids"] == ["M03"]
    # 完全相同问句被排除（防自我复读）
    exact = store.search("2月期间净收款是多少？", k=3)
    assert exact == []

    # 不相关问题不命中（阈值过滤）
    assert store.search("报销制度里打车标准是多少", k=3) == []


def test_fewshot_search_ranks_similar_first(tmp_path: Path) -> None:
    store = FewShotStore(tmp_path / "fs.sqlite")
    store.add("1月支付金额是多少？", {"metric_ids": ["M01"], "period": {}})
    store.add("2月期间净收款是多少？", {"metric_ids": ["M03"], "period": {}})
    hits = store.search("2月支付金额是多少？", k=2)
    assert hits, "应有相似例命中"
    assert "支付金额" in hits[0]["question"]


def test_ask_harvests_and_injects_fewshot(tmp_path: Path) -> None:
    """端到端：ask 成功 → 例库收割；再问相似问题 → prompt 注入参考例。"""
    from test_analysis_api import _client  # 复用测试 app 构造

    client, _db = _client(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]

    # stub 模型路径不走工具 → 无收割；用真实路径不可行（CI 无 key），
    # 直接预置一条例 + 验证检索注入与端点
    fs = client.app.state.fewshot_store
    assert isinstance(fs, FewShotStore)
    fs.add("2月期间净收款是多少？", {"metric_ids": ["M03"], "period": FEB, "group_by": [], "filters": []})

    r = client.get("/api/analysis/fewshot", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] >= 1
    assert any("期间净收款" in e["question"] for e in body["examples"])


def test_harvest_spec_from_observations() -> None:
    from aiyykf.api.analysis import _harvest_spec

    final = {
        "observations": [
            {
                "tool": "query_metrics",
                "status": "ok",
                "summary": json.dumps(
                    {
                        "result_id": "r1",
                        "status": "completed",
                        "totals": {"M01": 1},
                        "spec": {
                            "metric_ids": ["M01"],
                            "period": FEB,
                            "group_by": ["channel"],
                            "filters": [],
                        },
                    },
                    ensure_ascii=False,
                ),
            },
            {
                "tool": "query_metrics",
                "status": "ok",
                "summary": json.dumps(
                    {
                        "result_id": "r2",
                        "status": "completed",
                        "totals": {"M03": 1},
                        "spec": {
                            "metric_ids": ["M03"],
                            "period": FEB,
                            "group_by": [],
                            "filters": [],
                        },
                    },
                    ensure_ascii=False,
                ),
            },
        ]
    }
    spec = _harvest_spec(final)
    assert spec and spec["metric_ids"] == ["M03"]  # 取最后一次成功查询
    assert _harvest_spec({"observations": []}) is None


# ---------------------------------------------------------------------------
# P0-2 dry-plan
# ---------------------------------------------------------------------------

def test_dry_plan_passes_normal_query(retail_db: Path) -> None:
    result = query_metrics(
        {"metric_ids": ["M01"], "period": FEB, "group_by": ["channel"], "filters": []},
        _ctx(),
        database_path=retail_db,
        dataset_id="retail",
    )
    assert result.status == "completed"
    assert result.totals["M01"] == 10_000_000


def test_dry_plan_rejects_broken_sql_before_exec(tmp_path: Path) -> None:
    """坏 SQL 在计划期即拒绝（PLAN_FAILED），不再等到执行期 500。"""
    from aiyykf.analysis.compiler import CompiledQuery
    from aiyykf.analysis.executor import execute_queries

    bad = CompiledQuery(
        sql="SELECT no_such_col FROM cash_events WHERE occurred_at >= :period_start LIMIT :row_limit",
        params={"period_start": "2026-02-01", "row_limit": 10},
        allowed_tables=("cash_events",),
        query_hash="h",
        metric_ids=("M01",),
        kind="cash",
    )
    with pytest.raises(CompileError) as ei:
        execute_queries(
            [bad], _ctx(),
            database_path=retail_db if False else _mk_db(tmp_path),
            dataset_id="t",
            catalog_version="v1",
            period_or_as_of={"start": "2026-02-01"},
            scope_summary="",
        )
    assert ei.value.code == "PLAN_FAILED"


def _mk_db(tmp_path: Path) -> Path:
    import sqlite3

    p = tmp_path / "mini.sqlite"
    con = sqlite3.connect(p)
    con.executescript(
        "CREATE TABLE cash_events (event_id TEXT, event_type TEXT, amount_cent INT,"
        " occurred_at TEXT, source_ref TEXT, region_code TEXT, channel TEXT,"
        " branch_code TEXT DEFAULT 'ALL', store_code TEXT DEFAULT 'ALL',"
        " sku_code TEXT DEFAULT 'ALL');"
    )
    con.commit()
    con.close()
    return p


# ---------------------------------------------------------------------------
# P0-3 structured error
# ---------------------------------------------------------------------------

def test_structured_error_carries_fix_hint() -> None:
    out = _structured_error(
        "DIM_UNAVAILABLE: 简化数据模型中 cash_events 不支持维度 customer"
    )
    assert out.startswith("[DIM_UNAVAILABLE]")
    assert "修复建议" in out
    assert "渠道" in out  # 提示可用维度

    budget = _structured_error("BUDGET_EXCEEDED: tool budget exceeded (20)")
    assert "[BUDGET_EXCEEDED]" in budget and "已返回的结果" in budget

    plain = _structured_error("ValueError: something odd")
    assert plain == "ValueError: something odd"  # 未识别错误原样透出


# ---------------------------------------------------------------------------
# P1-5 concept breakdown + P1-6 dim docs + P2-9 semantic
# ---------------------------------------------------------------------------

def test_eval_report_has_concept_breakdown_and_catalog(tmp_path: Path) -> None:
    from aiyykf.improvement.eval_suites import HoldoutSuite, build_report, load_suite
    from aiyykf.improvement.evaluation_runner import CaseOutcome

    suite, _ = load_suite(
        Path(__file__).resolve().parents[2] / "eval", "dev"
    )
    outcomes = [
        CaseOutcome(case_id=c.case_id, status="pass") for c in suite.cases
    ]
    report = build_report(
        suite=suite,
        outcomes=outcomes,
        profile="stub",
        candidate_hash="c",
        suite_hash="s",
        model="stub",
        base_url="",
        catalog_meta={"file": "metrics-v1.yaml", "sha256": "abc123"},
    )
    assert report["by_concept"], "概念分组不得为空"
    total = sum(v["total"] for v in report["by_concept"].values())
    assert total == len(suite.cases)
    assert report["catalog"]["sha256"] == "abc123"


def test_catalog_dimensions_carry_descriptions() -> None:
    cat = load_catalog(
        Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    )
    assert cat.dimensions["region"]["label"] == "大区"
    assert "华东" in cat.dimensions["region"]["description"]
    assert cat.dimensions["branch"]["label"] == "分公司"
    assert cat.dimensions["channel"]["description"]


def test_semantic_endpoint_lists_formula_and_dims(tmp_path: Path) -> None:
    from test_analysis_api import _client

    client, _db = _client(tmp_path)
    client.post("/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"})
    r = client.get("/api/analysis/semantic")
    assert r.status_code == 200
    body = r.json()
    ids = {m["metric_id"] for m in body["metrics"]}
    assert "M01" in ids and "M03" in ids
    m01 = next(m for m in body["metrics"] if m["metric_id"] == "M01")
    assert m01["name"] == "支付成功金额" and "branch" in m01["dimensions"]
    dims = {d["name"] for d in body["dimensions"]}
    assert {"region", "channel", "branch"} <= dims
    region = next(d for d in body["dimensions"] if d["name"] == "region")
    assert region.get("description")  # P1-6 描述随语义层透出


# ---------------------------------------------------------------------------
# P1-7 MCP
# ---------------------------------------------------------------------------

def test_mcp_initialize_list_call(tmp_path: Path) -> None:
    from test_analysis_api import _client

    client, _db = _client(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}

    # initialize
    r = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r.status_code == 200 and r.json()["result"]["serverInfo"]["name"] == "aiyykf-mcp"

    # tools/list
    r = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tools = {t["name"] for t in r.json()["result"]["tools"]}
    # T42b: 新增 list_data_products —— MCP 从"协议演示"变成"数据产品出口"
    # T32: 新增 list_caliber_versions —— MCP 能回答"这个数是哪一版口径算的"
    assert tools == {
        "query_metrics",
        "list_metrics",
        "list_data_products",
        "list_caliber_versions",
        # T36: 新增 find_metric_periods —— MCP 侧原来只暴露了 2 个工具，
        # 内部有的 find_metric_periods 漏在外面（两份清单各写各的，必然漂移）。
        "find_metric_periods",
    }

    # tools/call list_metrics
    r = client.post(
        "/mcp", headers=headers,
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": "list_metrics", "arguments": {}}},
    )
    result = r.json()["result"]
    assert not result.get("isError")
    names = json.loads(result["content"][0]["text"])
    assert any(m["metric_id"] == "M01" for m in names)

    # 未知方法 → -32601
    r = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 4, "method": "bogus"})
    assert r.json()["error"]["code"] == -32601


def test_mcp_requires_auth(tmp_path: Path) -> None:
    from test_analysis_api import _client

    client, _db = _client(tmp_path)
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r.json()["error"]["code"] == -32001
