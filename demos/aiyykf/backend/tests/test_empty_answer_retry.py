"""P6-D 模型空应答加固：有界重试一次 + 明确 empty_answer 状态（fail-loud）。

约束回执：
- 重试只针对空内容（最多 1 次、同一问题/同一上下文）；网关瞬时错误另由
  F1-C 有界重试（test_gateway_transient_retry.py），4xx/真实失败不重试；
- 每次尝试都是真实模型调用（计入 model_requests 与耗时记录）；
- 重试/空应答以事件落进 observations（含 retry 标记与耗时），可审计；
- 仍空 → status=empty_answer、error 前缀 MODEL_EMPTY_ANSWER、可重试，
  不静默回落成「（无回答）」。
"""

from __future__ import annotations

import json
from typing import Any

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.agents.registry import ToolRegistry
from aiyykf.analysis.graph import run_analysis
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget


class ScriptedGateway(ModelGateway):
    """Test double：按脚本出应答；不触发任何真实网络调用。"""

    def __init__(self, replies: list[ModelReply]) -> None:
        super().__init__(api_key="scripted")
        self._replies = list(replies)
        self.calls = 0

    @property
    def is_stub(self) -> bool:
        return False

    def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:
        self.calls += 1
        if not self._replies:
            raise AssertionError("ScriptedGateway ran out of replies")
        return self._replies.pop(0)


def empty_reply() -> ModelReply:
    return ModelReply(content="", model="scripted")


def text_reply(content: str) -> ModelReply:
    return ModelReply(content=content, model="scripted")


def make_ctx(**budget_overrides) -> RequestContext:
    budget = Budget(**budget_overrides) if budget_overrides else Budget()
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-empty-answer",
        budget=budget,
    )


def run_script(replies: list[ModelReply], ctx: RequestContext | None = None):
    gateway = ScriptedGateway(replies)
    registry = ToolRegistry()
    final = run_analysis(
        gateway,
        registry,
        ctx=ctx or make_ctx(),
        question="2月净收款是多少？",
    )
    return gateway, final


def model_events(final: dict[str, Any]) -> list[dict[str, Any]]:
    return [o for o in (final.get("observations") or []) if o.get("tool") == "model_reply"]


# ---------------------------------------------------------------------------
# 1. 首次空 → 重试成功
# ---------------------------------------------------------------------------


def test_first_empty_reply_is_retried_and_retry_succeeds() -> None:
    """空内容有界重试一次：第二次有内容 → 正常作答，事件含 retry 标记。"""
    gateway, final = run_script([empty_reply(), text_reply("已为您核对完成。")])
    assert gateway.calls == 2  # 重试即第二次真实模型调用
    assert final["model_requests"] == 2
    assert final["status"] == "completed"
    assert final.get("content") == "已为您核对完成。"
    events = model_events(final)
    assert len(events) == 1
    payload = json.loads(events[0]["summary"])
    assert payload["retry"] is True
    assert events[0]["status"] == "retry"

# ---------------------------------------------------------------------------
# 2. 两次空 → empty_answer（fail-loud，不静默回落）
# ---------------------------------------------------------------------------


def test_two_empty_replies_yield_empty_answer_status() -> None:
    """重试仍为空 → 明确状态 empty_answer + MODEL_EMPTY_ANSWER + 可重试。"""
    gateway, final = run_script([empty_reply(), empty_reply()])
    assert gateway.calls == 2
    assert final["status"] == "empty_answer"
    assert str(final["error"]).startswith("MODEL_EMPTY_ANSWER")
    assert "可重试" in str(final["error"])
    assert final.get("content") is None  # 不编造内容
    events = model_events(final)
    assert len(events) == 2
    last = events[-1]
    assert last["status"] == "empty_answer"
    assert last["error_code"] == "MODEL_EMPTY_ANSWER"
    assert json.loads(last["summary"])["retryable"] is True

# ---------------------------------------------------------------------------
# 3. 非空不重试
# ---------------------------------------------------------------------------


def test_non_empty_reply_is_not_retried() -> None:
    """正常应答一次成 → 不触发重试，不产生 retry 事件。"""
    gateway, final = run_script([text_reply("已为您核对完成。")])
    assert gateway.calls == 1
    assert final["model_requests"] == 1
    assert final["status"] == "completed"
    assert model_events(final) == []

# ---------------------------------------------------------------------------
# 4. 重试上限：最多 1 次
# ---------------------------------------------------------------------------


def test_retry_is_bounded_to_one() -> None:
    """即使网关还能继续出空应答，也只重试一次（共 2 次调用）。"""
    gateway, final = run_script([empty_reply() for _ in range(5)])
    assert gateway.calls == 2
    assert final["status"] == "empty_answer"


def test_request_budget_allows_no_extra_call() -> None:
    """请求预算只剩一次时不多打一次模型：如实终止为 empty_answer。"""
    ctx = make_ctx(max_model_requests_per_turn=1)
    gateway, final = run_script([empty_reply(), empty_reply()], ctx=ctx)
    assert gateway.calls == 1
    assert final["status"] == "empty_answer"
    assert json.loads(model_events(final)[0]["summary"])["retry"] is False

# ---------------------------------------------------------------------------
# 5. 事件含 retry 标记与耗时；其他失败不被重试掩盖
# ---------------------------------------------------------------------------


def test_events_carry_retry_marker_and_duration() -> None:
    """每次空应答事件都带 retry 标记与本次调用耗时（可审计、计入耗时）。"""
    _gateway, final = run_script([empty_reply(), empty_reply()])
    for event in model_events(final):
        assert event["tool"] == "model_reply"
        payload = json.loads(event["summary"])
        assert "retry" in payload and isinstance(payload["retry"], bool)
        assert payload["error_code"] == "MODEL_EMPTY_ANSWER"
        assert float(event["duration_ms"]) >= 0
    assert model_events(final)[0]["duration_ms"] is not None


def test_non_transient_gateway_error_is_not_retried() -> None:
    """4xx（鉴权/参数）是真实失败：不重试、不改写状态。

    F1-C 起只有瞬时错误（超时/连接错误/429/5xx）才有界重试（见
    test_gateway_transient_retry.py）；4xx/未知错误照旧一次失败 fail-loud。
    """
    gateway, final = run_script([ModelReply(error="HTTP 401: unauthorized", model="scripted")])
    assert gateway.calls == 1
    assert final["status"] == "failed"
    assert final["error"] == "HTTP 401: unauthorized"
    assert model_events(final) == []


def test_tool_call_reply_is_not_retried() -> None:
    """工具调用应答不是空应答：走原工具路径，不触发空重试。"""
    reply = ModelReply(
        content=None,
        tool_calls=[
            {
                "id": "tc-1",
                "type": "function",
                "function": {"name": "list_metrics", "arguments": "{}"},
            }
        ],
        model="scripted",
    )
    gateway, final = run_script([reply, text_reply("已为您核对完成。")])
    assert gateway.calls == 2  # 正常的 select→act→select 循环，不是空重试
    assert model_events(final) == []
