"""Tool registry + ToolObservation (T04). Only explicitly registered tools run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from ..core.contracts import RequestContext
from ..core.policy import ServerPolicy, load_server_policy
from .summary import compact_summary


class ToolObservation(BaseModel):
    """Observable tool result. Never contains hidden reasoning."""

    model_config = ConfigDict(extra="forbid")

    call_id: str
    tool: str
    status: str  # ok | rejected | error
    summary: str = ""
    artifact_ids: list[str] = Field(default_factory=list)
    error_code: str | None = None
    retryable: bool = False
    usage: dict[str, Any] = Field(default_factory=dict)


@dataclass
class _Tool:
    name: str
    fn: Callable[..., Any]
    parameters: dict[str, Any]
    description: str = ""


class ToolRegistry:
    """The registry of tools the model may call.

    A8: the registry enforces the server policy's tool **allowlist**. A
    policy that only lists the allowed tools in a YAML file is a promise
    nobody checks; refusing the call here is what makes it a control.
    """

    def __init__(
        self,
        policy: ServerPolicy | None = None,
        *,
        enforce_policy: bool = True,
    ) -> None:
        self._tools: dict[str, _Tool] = {}
        self._call_counts: dict[str, int] = {}
        # Load lazily-but-once: the policy file is read at construction so a
        # missing file is visible immediately (an empty allowlist means
        # "no restriction recorded", not "nothing is allowed").
        self._policy = policy if policy is not None else load_server_policy()
        # A test that registers a fake tool name ("echo", "ok") needs to opt
        # out of the allowlist. Making that opt-out explicit — and required —
        # is the point: the allowlist is enforced everywhere else, so a test
        # that disables it is visible in the diff.
        self._enforce_policy = enforce_policy

    def register(
        self,
        name: str,
        fn: Callable[..., Any],
        parameters: dict[str, Any],
        description: str = "",
    ) -> None:
        self._tools[name] = _Tool(
            name=name, fn=fn, parameters=parameters, description=description
        )

    def names(self) -> list[str]:
        """The registered tool names — used by the MCP drift guard."""
        return list(self._tools)

    def schemas(self) -> list[dict[str, Any]]:
        out = []
        for t in self._tools.values():
            out.append(
                {
                    "name": t.name,
                    "description": t.description or t.name,
                    "parameters": t.parameters,
                }
            )
        return out

    def invoke(
        self,
        name: str,
        args: dict[str, Any],
        ctx: RequestContext,
        call_id: str,
    ) -> ToolObservation:
        key = ctx.trace_id
        used = self._call_counts.get(key, 0)
        if used >= ctx.budget.max_tool_calls_per_turn:
            return ToolObservation(
                call_id=call_id,
                tool=name,
                status="rejected",
                error_code="BUDGET_EXCEEDED",
                summary=f"tool budget exceeded ({ctx.budget.max_tool_calls_per_turn})",
            )

        if not call_id:
            return ToolObservation(
                call_id=call_id,
                tool=name,
                status="rejected",
                error_code="BAD_TOOL_CALL_ID",
                summary="tool_call_id missing",
            )

        if self._enforce_policy and not self._policy.allows(name):
            return ToolObservation(
                call_id=call_id,
                tool=name,
                status="rejected",
                error_code="TOOL_NOT_ALLOWED",
                summary=(
                    f"tool not allowed by server policy: {name}"
                    f" (allowed: {', '.join(self._policy.allowed_tools) or 'none'})"
                ),
            )

        tool = self._tools.get(name)
        if tool is None:
            return ToolObservation(
                call_id=call_id,
                tool=name,
                status="rejected",
                error_code="UNKNOWN_TOOL",
                summary=f"tool not registered: {name}",
            )

        err = _validate_args(tool.parameters, args)
        if err:
            return ToolObservation(
                call_id=call_id,
                tool=name,
                status="rejected",
                error_code="INVALID_ARGS",
                summary=err,
            )

        try:
            result = tool.fn(**args)
        except Exception as exc:  # noqa: BLE001 — surface as observable error
            return ToolObservation(
                call_id=call_id,
                tool=name,
                status="error",
                error_code="TOOL_ERROR",
                summary=_structured_error(str(exc)),
                retryable=False,
            )

        self._call_counts[key] = used + 1
        return ToolObservation(
            call_id=call_id,
            tool=name,
            status="ok",
            summary=_as_summary(result),
            usage={"tool_calls": used + 1},
        )


def _structured_error(raw: str) -> str:
    """结构化错误+修复提示（P0-3，WrenAI/DB-GPT 设计借鉴）。

    模型可读的错误码 + 一句修复指引，让 graph 的自愈循环有明确方向，
    而不是对着裸异常文本盲目重试。
    """
    text = raw[:400]
    fixes = [
        ("DIM_UNAVAILABLE", "该维度在当前数据集不可用；请改用 渠道/地区/分公司/门店/商品 或去掉该条件"),
        ("PLAN_FAILED", "查询计划校验失败；请检查期间格式（YYYY-MM-DD）与筛选值"),
        ("UNSUPPORTED_OP", "不支持该筛选操作符；可用 eq/gte/lte/gt/lt/in"),
        ("MIXED_GRAIN", "transaction 与 snapshot 指标不能混查；请拆成多次 query_metrics"),
        ("EMPTY_METRICS", "metric_ids 不能为空；可用 list_metrics 查看可用指标"),
        ("BUDGET_EXCEEDED", "调用预算耗尽；请基于已返回的结果作答，不要再发起查询"),
        ("ACCESS_DENIED", "当前身份无权访问；请说明权限限制，不要重试"),
        ("SCOPE_NOT_ENFORCEABLE", "当前数据集无法按身份范围过滤；请拒绝执行以免越权"),
    ]
    for code, fix in fixes:
        if code in text:
            return f"[{code}] {text.split(chr(10))[0][:180]}；修复建议：{fix}"
    return text


def _validate_args(schema: dict[str, Any], args: dict[str, Any]) -> str | None:
    if not isinstance(args, dict):
        return "args must be object"
    props = schema.get("properties") or {}
    required = schema.get("required") or []
    for r in required:
        if r not in args:
            return f"missing required field: {r}"
    for k, v in args.items():
        if k not in props:
            return f"unexpected field: {k}"
        expected = props[k].get("type")
        if expected == "string" and not isinstance(v, str):
            return f"field {k} must be string"
        if expected == "integer" and not isinstance(v, int):
            return f"field {k} must be integer"
        if expected == "number" and not isinstance(v, (int, float)):
            return f"field {k} must be number"
        if expected == "boolean" and not isinstance(v, bool):
            return f"field {k} must be boolean"
        if expected == "array" and not isinstance(v, list):
            return f"field {k} must be array"
        if expected == "object" and not isinstance(v, dict):
            return f"field {k} must be object"
    return None


def _as_summary(result: Any) -> str:
    """Serialize a tool result into the summary the model and UI read.

    The summary must ALWAYS be valid JSON: the graph ground check, the
    few-shot harvester and the frontend canvas all parse it. The old
    implementation sliced the JSON at 2000 characters, which cut the payload
    mid-string and made every consumer fail silently (see
    aiyykf.agents.summary for the measurements). Compaction now happens on
    the value level, so the result is parseable by construction.
    """
    return compact_summary(result)
