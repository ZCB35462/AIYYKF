"""F1-C 网关瞬时错误有界重试：超时/连接错误/HTTP 429/5xx 重试 1 次，4xx 不重试。

约束回执：
- 只对瞬时错误有界重试（最多 1 次、同一问题/同一上下文）；4xx（鉴权/参数）
  与未知错误不重试 —— 真实失败不被重试掩盖；
- 重试前校验请求预算（不足则不多打一次）；
- 每次重试写观测事件（retry/reason/attempt/duration_ms），计入 model_requests；
- 两次仍失败 → 保持 MODEL_NO_ANSWER + retryable（不新造错误码、不伪装成功）。
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from aiyykf.agents.model_gateway import ModelGateway, ModelReply, classify_transient_error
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


def fail_reply(error: str) -> ModelReply:
    return ModelReply(error=error, model="scripted")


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
        trace_id="t-transient",
        budget=budget,
    )


def run_script(replies: list[ModelReply], ctx: RequestContext | None = None):
    gateway = ScriptedGateway(replies)
    final = run_analysis(
        gateway,
        ToolRegistry(),
        ctx=ctx or make_ctx(),
        question="2月净收款是多少？",
    )
    return gateway, final


def model_events(final: dict[str, Any]) -> list[dict[str, Any]]:
    return [o for o in (final.get("observations") or []) if o.get("tool") == "model_reply"]


# ---------------------------------------------------------------------------
# 1-3. 瞬时错误重试一次后成功（超时 / 5xx / 429）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        ("network: timed out", "timeout"),
        ("HTTP 503: service unavailable", "transient_http"),
        ("HTTP 429: rate limited", "transient_http"),
    ],
)
def test_transient_error_retries_once_then_succeeds(error: str, reason: str) -> None:
    """瞬时错误（超时/5xx/429）重试一次即成功：2 次调用 + retry 事件。"""
    gateway, final = run_script([fail_reply(error), text_reply("已为您核对完成。")])
    assert gateway.calls == 2
    assert final["model_requests"] == 2
    assert final["status"] == "completed"
    events = model_events(final)
    assert len(events) == 1
    payload = json.loads(events[0]["summary"])
    assert payload["retry"] is True
    assert payload["reason"] == reason
    assert payload["attempt"] == 1
    assert float(events[0]["duration_ms"]) >= 0

# ---------------------------------------------------------------------------
# 4. 4xx（鉴权/参数）不重试
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("error", ["HTTP 401: unauthorized", "HTTP 400: bad request"])
def test_non_transient_4xx_is_not_retried(error: str) -> None:
    """4xx 是真实失败：1 次调用即失败，不写 retry 事件、不改写状态。"""
    gateway, final = run_script([fail_reply(error)])
    assert gateway.calls == 1
    assert final["status"] == "failed"
    assert final["error_code"] == "MODEL_NO_ANSWER"
    assert final["retryable"] is True
    assert final["error"] == error
    assert model_events(final) == []


def test_unknown_error_text_is_not_retried() -> None:
    """未知错误文本不猜瞬时性：不重试（宁可 fail-loud，不掩盖真实失败）。"""
    gateway, final = run_script([fail_reply("boom")])
    assert gateway.calls == 1
    assert final["status"] == "failed"
    assert model_events(final) == []

# ---------------------------------------------------------------------------
# 5. 请求预算不足不重试（不多打一次）
# ---------------------------------------------------------------------------


def test_request_budget_allows_no_extra_call() -> None:
    """预算只剩一次时不多打一次模型：如实失败（MODEL_NO_ANSWER）。"""
    ctx = make_ctx(max_model_requests_per_turn=1)
    gateway, final = run_script(
        [fail_reply("HTTP 503: upstream"), text_reply("已为您核对完成。")],
        ctx=ctx,
    )
    assert gateway.calls == 1
    assert final["status"] == "failed"
    assert final["error_code"] == "MODEL_NO_ANSWER"
    events = model_events(final)
    assert len(events) == 1
    assert json.loads(events[0]["summary"])["retry"] is False

# ---------------------------------------------------------------------------
# 6. 两次仍失败 → 保持 MODEL_NO_ANSWER + retryable（不伪装成功）
# ---------------------------------------------------------------------------


def test_two_transient_failures_stay_failed_with_no_answer_code() -> None:
    """重试后仍失败必须仍然失败：不新造错误码、不伪装成功。"""
    gateway, final = run_script(
        [fail_reply("HTTP 500: upstream"), fail_reply("HTTP 500: upstream"), text_reply("不该被用到")]
    )
    assert gateway.calls == 2  # 有界：最多 1 次重试
    assert final["status"] == "failed"
    assert final["error_code"] == "MODEL_NO_ANSWER"
    assert final["retryable"] is True
    assert not (final.get("content") or "").strip()
    events = model_events(final)
    assert len(events) == 2  # 每次瞬时失败都落事件（与空应答路径同口径）
    assert json.loads(events[0]["summary"])["retry"] is True
    assert json.loads(events[1]["summary"])["retry"] is False  # 上限后如实终止

# ---------------------------------------------------------------------------
# 7. 事件含 retry 标记 / 分类矩阵
# ---------------------------------------------------------------------------


def test_retry_event_carries_reason_attempt_and_duration() -> None:
    """事件字段齐全：retry/reason/attempt/duration_ms 可审计。

    重试上限 1 次 —— 全程最多只有「决定重试」那一条事件。
    """
    _gateway, final = run_script(
        [fail_reply("network: connection refused"), text_reply("已为您核对完成。")]
    )
    events = model_events(final)
    assert len(events) == 1
    payload = json.loads(events[0]["summary"])
    assert payload["retry"] is True
    assert payload["reason"] == "transient_network"
    assert payload["attempt"] == 1
    assert float(events[0]["duration_ms"]) >= 0


def test_classify_transient_error_matrix() -> None:
    """错误分类矩阵：429/5xx → transient_http；超时 → timeout；连接错误 →
    transient_network；4xx/未知 → None（不重试）。
    """
    assert classify_transient_error("HTTP 429: slow down") == "transient_http"
    assert classify_transient_error("HTTP 500: boom") == "transient_http"
    assert classify_transient_error("HTTP 503: upstream") == "transient_http"
    assert classify_transient_error("network: timed out") == "timeout"
    assert classify_transient_error("network: <urlopen error timed out>") == "timeout"
    assert classify_transient_error("network: connection refused") == "transient_network"
    assert classify_transient_error("HTTP 401: unauthorized") is None
    assert classify_transient_error("HTTP 400: bad request") is None
    assert classify_transient_error("boom") is None
    assert classify_transient_error(None) is None
