"""T04 runtime: bounded LangGraph tool loop with budget + observations."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from ..core.contracts import RequestContext, RunView
from .model_gateway import ModelGateway
from .registry import ToolObservation, ToolRegistry


@dataclass
class TurnResult:
    run_id: str
    state: str
    content: str | None = None
    observations: list[ToolObservation] = field(default_factory=list)
    model_requests: int = 0
    error: str | None = None


class AgentRuntime:
    """Single-workspace agent turn. LangGraph graph is the formal loop backbone.

    For T04 we implement the same node semantics (select → act → observe → continue)
    with an explicit loop; full StateGraph wiring lands with checkpoint work.
    """

    def __init__(self, gateway: ModelGateway, registry: ToolRegistry) -> None:
        self.gateway = gateway
        self.registry = registry

    def run_turn(
        self,
        *,
        workspace: str,
        message: str,
        ctx: RequestContext,
        thread_id: str | None = None,
        system_prompt: str = "",
        max_iterations: int | None = None,
    ) -> TurnResult:
        run_id = str(uuid.uuid4())
        max_iter = max_iterations or ctx.budget.max_model_requests_per_turn
        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": message})

        observations: list[ToolObservation] = []
        model_requests = 0
        tool_schemas = self.registry.schemas()

        for _ in range(max_iter):
            if model_requests >= ctx.budget.max_model_requests_per_turn:
                return TurnResult(
                    run_id=run_id,
                    state="budget_exceeded",
                    observations=observations,
                    model_requests=model_requests,
                    error="model request budget exceeded",
                )

            reply = self.gateway.respond(messages, tool_schemas)
            model_requests += 1

            if not reply.ok:
                return TurnResult(
                    run_id=run_id,
                    state="failed",
                    observations=observations,
                    model_requests=model_requests,
                    error=reply.error,
                )

            if reply.tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": reply.content,
                        "tool_calls": reply.tool_calls,
                    }
                )
                for tc in reply.tool_calls:
                    fn = tc.get("function") or {}
                    name = fn.get("name") or ""
                    raw_args = fn.get("arguments") or "{}"
                    try:
                        import json

                        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except json.JSONDecodeError:
                        args = {}
                    call_id = tc.get("id") or ""
                    obs = self.registry.invoke(name, args, ctx, call_id)
                    observations.append(obs)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id or name,
                            "name": name,
                            "content": obs.summary,
                        }
                    )
                    if obs.status == "rejected" and obs.error_code == "BUDGET_EXCEEDED":
                        return TurnResult(
                            run_id=run_id,
                            state="budget_exceeded",
                            observations=observations,
                            model_requests=model_requests,
                            error=obs.summary,
                        )
                continue

            return TurnResult(
                run_id=run_id,
                state="completed",
                content=reply.content,
                observations=observations,
                model_requests=model_requests,
            )

        return TurnResult(
            run_id=run_id,
            state="budget_exceeded",
            observations=observations,
            model_requests=model_requests,
            error="max iterations reached",
        )
