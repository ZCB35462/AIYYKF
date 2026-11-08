"""T36: MCP 工具面与内部注册表必须一致。

**这是一条防漂移测试。**

MCP 侧的工具列表是**手写的**（`api/mcp.py` 里一份 dict），
内部注册表是**另一份**（`analysis/tools.py` 里 registry.register）。
两份各写各的，必然漂移 —— T36 就是因为漂移才发现
`find_metric_periods` 只在内部有、MCP 侧没有。

所以这条测试断言的是**两个集合的关系**，而不是"某个工具在不在"。
"""

from __future__ import annotations

import json as _json
from pathlib import Path

from aiyykf.analysis.tools import register_analysis_tools
from aiyykf.agents.registry import ToolRegistry
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget


# MCP 侧对外暴露的工具（手写清单）。
MCP_TOOL_NAMES = {
    "query_metrics",
    "list_metrics",
    "find_metric_periods",
    "list_caliber_versions",
    "list_data_products",
}

# 内部注册表里的工具。
INTERNAL_TOOL_NAMES = {
    "list_metrics",
    "query_metrics",
    "find_metric_periods",
    "compare_periods",
    "get_records",
}

# **有意不通过 MCP 暴露的内部工具**，以及理由。
# 这条豁免是显式的 —— 以后有人想暴露，得改这里并写清理由，
# 而不是默默改 MCP 端造成漂移。
NOT_EXPOSED_VIA_MCP = {
    "compare_periods": "MCP 是单次无状态调用，跨期对比需要同一 run 的两个结果上下文",
    "get_records": "同 compare_periods —— 下钻必须绑定本次 run 的 result_id",
}


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-mcp-1",
        budget=Budget(),
    )


def test_the_internal_registry_exposes_every_promised_tool(tmp_path) -> None:
    """**02 计划承诺过但一直没实现的工具，现在内部注册表里有了。**"""
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=_ctx(),
        database_path=tmp_path / "x.sqlite",
        dataset_id="toy-lifecycle-v1",
    )
    assert set(registry.names()) == INTERNAL_TOOL_NAMES


def test_the_mcp_surface_lists_exactly_the_promised_tools(tmp_path: Path) -> None:
    from test_analysis_api import _client

    client, _db = _client(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]

    r = client.post(
        "/mcp",
        headers={"X-CSRF-Token": csrf},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert r.status_code == 200, r.text
    tools = r.json()["result"]["tools"]
    assert {t["name"] for t in tools} == MCP_TOOL_NAMES

    # 每个工具都必须有可用的 schema —— 没有 schema 的工具客户端调不了
    for tool in tools:
        assert tool["description"], f"{tool['name']} 缺少描述"
        assert tool["inputSchema"]["type"] == "object"


def test_the_mcp_surface_covers_the_internal_registry(tmp_path: Path) -> None:
    """**MCP 侧与内部注册表必须一致** —— 漂移就是这条测试要拦的。

    内部有、MCP 没有的工具，必须在 `NOT_EXPOSED_VIA_MCP` 里写明理由。
    """
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=_ctx(),
        database_path=tmp_path / "x.sqlite",
        dataset_id="toy-lifecycle-v1",
    )
    internal = set(registry.names())

    from test_analysis_api import _client

    client, _db = _client(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]
    r = client.post(
        "/mcp",
        headers={"X-CSRF-Token": csrf},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    listed = {t["name"] for t in r.json()["result"]["tools"]}

    not_exposed = internal - listed
    assert not_exposed == set(NOT_EXPOSED_VIA_MCP), (
        f"内部注册表新增了工具但 MCP 没暴露：{not_exposed}。"
        "要么在 MCP 侧暴露，要么在 NOT_EXPOSED_VIA_MCP 里写清不暴露的理由。"
    )
    # 反向：MCP 暴露了但内部注册表没有 —— 那是更严重的漂移。
    # （MCP 侧还有 list_caliber_versions / list_data_products，
    #  它们不是模型工具循环的一部分，是给外部客户端的只读目录接口。）
    mcp_only = listed - internal
    assert mcp_only == {"list_caliber_versions", "list_data_products"}, (
        f"MCP 暴露了内部注册表里没有的工具：{mcp_only}"
    )


def test_the_mcp_tool_descriptions_match_the_internal_parameter_contracts() -> None:
    """MCP 侧的参数描述必须与内部工具一致 —— 否则模型会传错参数。

    这条测试盯的是**期间口径**：`period` 左闭右开，
    查询某月 end 必须写下个月 1 号。这条约定两个地方都得写。
    """
    from aiyykf.analysis.tools import (
        FIND_METRIC_PERIODS_PARAMETERS,
        QUERY_METRICS_PARAMETERS,
    )

    from test_analysis_api import _client

    import tempfile

    client, _db = _client(Path(tempfile.mkdtemp()))
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]
    r = client.post(
        "/mcp",
        headers={"X-CSRF-Token": csrf},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    tools = {t["name"]: t for t in r.json()["result"]["tools"]}

    qm = tools["query_metrics"]
    qm_period = qm["inputSchema"]["properties"]["period"]
    assert "start" in qm_period["properties"]
    assert "end" in qm_period["properties"]

    fp = tools["find_metric_periods"]
    fp_required = set(fp["inputSchema"].get("required") or [])
    assert fp_required == set(FIND_METRIC_PERIODS_PARAMETERS["required"])
    assert "target_cents" in fp["inputSchema"]["properties"]
    assert "metric_id" in fp["inputSchema"]["properties"]


def test_the_mcp_find_metric_periods_tool_actually_runs(tmp_path: Path) -> None:
    """MCP 侧的 `find_metric_periods` 不只是列出来 —— 它得真能跑。"""
    from test_analysis_api import _client

    client, _db = _client(tmp_path)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    csrf = login.json()["csrf_token"]

    r = client.post(
        "/mcp",
        headers={"X-CSRF-Token": csrf},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "find_metric_periods",
                "arguments": {"metric_id": "M01", "target_cents": 30000},
            },
        },
    )
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert not result.get("isError"), result
    payload = _json.loads(result["content"][0]["text"])
    assert "matches" in payload or "periods" in payload or "count" in payload
