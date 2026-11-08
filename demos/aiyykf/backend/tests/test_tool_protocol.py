"""T04 tool protocol: unknown tool, schema errors, budget, observations."""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.agents.registry import ToolObservation, ToolRegistry
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget


def make_ctx(**budget_overrides) -> RequestContext:
    budget = Budget(**budget_overrides) if budget_overrides else Budget()
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-EAST"}),
        ),
        release_id="rel-1",
        trace_id="t-1",
        budget=budget,
    )


def test_unknown_tool_is_not_executed() -> None:
    registry = ToolRegistry(enforce_policy=False)
    ctx = make_ctx()
    obs = registry.invoke("run_shell", {"cmd": "x"}, ctx, "call-1")
    assert obs.status == "rejected"
    assert obs.error_code == "UNKNOWN_TOOL"


def test_bad_schema_rejected() -> None:
    registry = ToolRegistry(enforce_policy=False)

    def echo_tool(message: str) -> str:
        return message

    registry.register(
        name="echo",
        fn=echo_tool,
        parameters={
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
        },
    )
    ctx = make_ctx()
    obs = registry.invoke("echo", {"message": 123}, ctx, "call-2")
    assert obs.status == "rejected"
    assert obs.error_code == "INVALID_ARGS"


def test_tool_call_id_mismatch_recorded() -> None:
    registry = ToolRegistry(enforce_policy=False)

    def ok_tool(x: int) -> int:
        return x

    registry.register(
        name="ok",
        fn=ok_tool,
        parameters={
            "type": "object",
            "properties": {"x": {"type": "integer"}},
            "required": ["x"],
        },
    )
    ctx = make_ctx()
    obs = registry.invoke("ok", {"x": 1}, ctx, "")
    assert obs.status == "rejected"
    assert obs.error_code == "BAD_TOOL_CALL_ID"


def test_budget_blocks_excess_tool_calls() -> None:
    registry = ToolRegistry(enforce_policy=False)

    def ok_tool(x: int) -> int:
        return x

    registry.register(
        name="ok",
        fn=ok_tool,
        parameters={
            "type": "object",
            "properties": {"x": {"type": "integer"}},
            "required": ["x"],
        },
    )
    ctx = make_ctx(max_tool_calls_per_turn=1)
    obs1 = registry.invoke("ok", {"x": 1}, ctx, "c1")
    assert obs1.status == "ok"
    obs2 = registry.invoke("ok", {"x": 2}, ctx, "c2")
    assert obs2.status == "rejected"
    assert obs2.error_code == "BUDGET_EXCEEDED"


def test_observation_has_no_hidden_reasoning() -> None:
    obs = ToolObservation(
        call_id="c1",
        tool="echo",
        status="ok",
        summary="hi",
        artifact_ids=[],
    )
    dumped = obs.model_dump()
    assert "reasoning" not in dumped
    assert "hidden" not in str(dumped)
