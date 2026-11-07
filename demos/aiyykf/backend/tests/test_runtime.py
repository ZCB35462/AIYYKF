"""T04 runtime: one tool round-trip then finish."""

from __future__ import annotations

from pathlib import Path

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.agents.registry import ToolRegistry
from aiyykf.agents.runtime import AgentRuntime
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget


class ScriptedGateway(ModelGateway):
    """Test double: scripted replies, not a mock of ModelGateway internals."""

    def __init__(self, replies: list[ModelReply]) -> None:
        super().__init__(api_key="scripted")
        self._replies = list(replies)
        self.calls = 0

    @property
    def is_stub(self) -> bool:
        return False

    def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:
        self.calls += 1
        return self._replies.pop(0)


def make_ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-EAST"}),
        ),
        release_id="rel-1",
        trace_id="t-run",
        budget=Budget(),
    )


def test_tool_roundtrip_then_complete() -> None:
    registry = ToolRegistry()

    def list_metrics(topic: str) -> dict:
        return {"metrics": ["M01", "M03"]}

    registry.register(
        name="list_metrics",
        fn=list_metrics,
        parameters={
            "type": "object",
            "properties": {"topic": {"type": "string"}},
            "required": ["topic"],
        },
    )

    gateway = ScriptedGateway(
        [
            ModelReply(
                content=None,
                tool_calls=[
                    {
                        "id": "tc-1",
                        "type": "function",
                        "function": {
                            "name": "list_metrics",
                            "arguments": '{"topic": "净收"}',
                        },
                    }
                ],
                model="scripted",
            ),
            ModelReply(content="净收可用 M01-M03", model="scripted"),
        ]
    )

    runtime = AgentRuntime(gateway, registry)
    result = runtime.run_turn(
        workspace="analysis",
        message="净收有哪些指标？",
        ctx=make_ctx(),
    )
    assert result.state == "completed"
    assert result.model_requests == 2
    assert len(result.observations) == 1
    assert result.observations[0].status == "ok"
    assert "M01" in result.observations[0].summary
    assert result.content == "净收可用 M01-M03"


def test_unknown_tool_fails_closed() -> None:
    registry = ToolRegistry()
    gateway = ScriptedGateway(
        [
            ModelReply(
                tool_calls=[
                    {
                        "id": "tc-x",
                        "type": "function",
                        "function": {
                            "name": "run_shell",
                            "arguments": '{"cmd":"rm"}',
                        },
                    }
                ]
            ),
            ModelReply(content="ok"),
        ]
    )
    runtime = AgentRuntime(gateway, registry)
    result = runtime.run_turn(
        workspace="analysis",
        message="x",
        ctx=make_ctx(),
    )
    assert result.observations[0].status == "rejected"
    assert result.observations[0].error_code == "UNKNOWN_TOOL"
