"""Model gateway: OpenAI-compatible + offline stub (T04)."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ModelReply:
    content: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    model: str = "stub"
    usage: dict[str, int] = field(default_factory=dict)
    error: str | None = None
    # T31: measured call latency (ms) and time-to-first-token (ms).
    # latency_ms is None when the call never reached the network.
    latency_ms: float | None = None
    ttfb_ms: float | None = None
    # A15: the provider stopped because it hit the token cap
    # (finish_reason="length"). The content is then a **half answer**
    # — the tail sections are simply missing.
    #
    # The old gateway never looked at finish_reason, so a truncated
    # answer was returned as if it were complete. Measured: with
    # max_tokens=2048 and a reasoning model, 1860 of those tokens went
    # to reasoning and the content stopped mid-section.
    truncated: bool = False
    finish_reason: str = ""

    @property
    def ok(self) -> bool:
        return self.error is None


# Token usage keys we persist. Providers may return extra keys
# (e.g. reasoning_tokens); they are kept when present so the cost report
# can reason about them, but never invented.
_USAGE_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")


def _normalize_usage(raw: dict[str, Any] | None) -> dict[str, int]:
    """Normalize a provider usage payload into flat int counters.

    Missing keys become 0. total_tokens is derived when the provider omits it.
    Non-numeric values are ignored rather than raising — a malformed usage
    block must not fail the call that produced it.
    """
    raw = raw or {}
    out: dict[str, int] = {}
    for key in _USAGE_KEYS:
        value = raw.get(key)
        try:
            out[key] = int(value) if value is not None else 0
        except (TypeError, ValueError):
            out[key] = 0
    if not out.get("total_tokens"):
        out["total_tokens"] = out.get("prompt_tokens", 0) + out.get("completion_tokens", 0)
    return out


# F1-C：网关瞬时错误分类 —— 有界重试只针对这些；4xx（鉴权/参数）与未知
# 错误是真实失败，不重试（重试只会掩盖它们）。
def classify_transient_error(error: str | None) -> str | None:
    """把网关 error 文本分类为瞬时错误原因；非瞬时返回 None（不重试）。

    网关自己产出的 error 形态固定（见下方 except 分支）：
      "HTTP <code>: <detail>"  → 429/5xx = "transient_http"；其余 4xx = None
      "network: <exc>"         → 超时 = "timeout"；其余连接错误 = "transient_network"
    返回值用作观测事件的 reason（retry/reason/attempt 可审计）。
    """
    text = (error or "").strip()
    if not text:
        return None
    if text.startswith("HTTP "):
        try:
            code = int(text[5:].split(":", 1)[0].strip())
        except ValueError:
            return None
        if code == 429 or 500 <= code <= 599:
            return "transient_http"
        return None
    if text.lower().startswith("network:"):
        lowered = text.lower()
        if "timed out" in lowered or "timeout" in lowered:
            return "timeout"
        return "transient_network"
    return None


class ModelGateway:
    """Text model client. Stub mode when no API key configured.

    M0 P02：离线/真实网关同一入口 —— offline=True 时**即使有密钥也只走
    stub**，联网函数直接抛错（截断调用）；test_double=True 是测试替身，
    显式标 test-double，永远不算 real。执行身份看 execution_kind
    （real | stub | test-double），没有凭据的调用不得标 real。
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 30.0,
        metrics: Any = None,
        trace_id: str | None = None,
        stream: bool = False,
        max_output_tokens: int | None = None,
        offline: bool = False,
        test_double: bool = False,
        temperature: float | None = 0.0,
        seed: int | None = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("AIYYKF_MODEL_API_KEY")
        self.base_url = (base_url or os.environ.get("AIYYKF_MODEL_BASE_URL") or "").rstrip(
            "/"
        )
        self.model = model or os.environ.get("AIYYKF_MODEL_NAME") or "stub"
        self.timeout = timeout
        # T31: optional latency/usage collector. When present, every model
        # round trip reports its measured duration, token usage and (for the
        # first call of a turn) time-to-first-token. Instrumentation is
        # best-effort: a collector failure must never break a model call.
        self._metrics = metrics
        self._trace_id = trace_id
        # T31: opt-in streaming. Only the measurement harness turns this on —
        # the product path stays on plain requests so behaviour is unchanged.
        self.stream = stream
        # A8: the output-token reserve from the server policy. The provider
        # is told how many tokens it may spend on the answer, so a runaway
        # generation cannot eat the whole window.
        self.max_output_tokens = max_output_tokens
        # A8: the external-request cap. A model round trip is an outbound
        # request like any other, so it reserves a slot too.
        self.request_budget: Any = None
        # P02：离线开关与测试替身份。offline 优先于任何密钥；test_double
        # 是显式标注的替身，两者都不触网。
        self.offline = bool(offline)
        self._test_double = bool(test_double)
        # 确定性采样：temperature 默认 0 —— 模型工具选择不再靠采样
        # （holdout-002/rag-dev-017/rag-dev-009 同根因）。seed 可选；
        # 显式传 None = 不发该字段（兼容不支持该参数的端点）。
        self.temperature = temperature
        self.seed = seed

    def _sampling_params(self) -> dict[str, Any]:
        """请求载荷里的采样控制字段；None 的字段不发送（向后兼容）。"""
        out: dict[str, Any] = {}
        if self.temperature is not None:
            out["temperature"] = self.temperature
        if self.seed is not None:
            out["seed"] = self.seed
        return out

    def force_offline(self) -> None:
        """显式 use_real_model=False → 强制离线：环境/配置里有密钥也不联网。"""
        self.offline = True

    def bind_turn(
        self,
        *,
        metrics: Any = None,
        trace_id: str | None = None,
        max_output_tokens: int | None = None,
        request_budget: Any = None,
    ) -> None:
        """每轮的采集器/预算在统一入口构造后按轮绑定（P02 同一入口）。"""
        if metrics is not None:
            self._metrics = metrics
        if trace_id is not None:
            self._trace_id = trace_id
        if max_output_tokens is not None:
            self.max_output_tokens = max_output_tokens
        if request_budget is not None:
            self.request_budget = request_budget

    def _record_call(
        self,
        reply: "ModelReply",
        *,
        duration_ms: float,
        ttfb_ms: float | None = None,
    ) -> None:
        if self._metrics is None:
            return
        try:
            self._metrics.record_model_call(
                duration_ms=duration_ms,
                usage=reply.usage,
                ttfb_ms=ttfb_ms,
                trace_id=self._trace_id,
            )
        except Exception:  # noqa: BLE001 — instrumentation must never break a call
            pass

    @property
    def is_stub(self) -> bool:
        # P02：离线/测试替身/无凭据都是 stub —— 没有凭据不得标 real
        return self.offline or self._test_double or not self.api_key

    @property
    def execution_kind(self) -> str:
        """执行身份（P02）：real | stub | test-double，三者不混写。

        只有真正持有凭据且未强制离线才是 real；测试替身永远是 test-double。
        """
        if self._test_double:
            return "test-double"
        return "stub" if self.is_stub else "real"

    def respond(
        self,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]] | None = None,
        *,
        deadline: float | None = None,
    ) -> ModelReply:
        # A8: refuse the outbound call before it is made, not after it
        # has already cost money.
        if self.request_budget is not None:
            self.request_budget.require()
        if self.is_stub:
            started = time.perf_counter()
            reply = self._stub_reply(messages, tool_schemas or [])
            reply.latency_ms = (time.perf_counter() - started) * 1000.0
            self._record_call(reply, duration_ms=reply.latency_ms)
            return reply
        started = time.perf_counter()
        reply: ModelReply | None = None
        if self.stream:
            reply = self._openai_reply_stream(messages, tool_schemas or [])
            if not reply.ok:
                # Provider refused streaming (HTTP 4xx). Retry once with the
                # plain request so a missing stream feature never breaks the
                # turn; the fallback reply simply has no first-token figure.
                reply = self._openai_reply(messages, tool_schemas or [])
        else:
            reply = self._openai_reply(messages, tool_schemas or [])
        reply.latency_ms = (time.perf_counter() - started) * 1000.0
        self._record_call(reply, duration_ms=reply.latency_ms, ttfb_ms=reply.ttfb_ms)
        return reply

    def _stub_reply(
        self, messages: list[dict[str, Any]], tool_schemas: list[dict[str, Any]]
    ) -> ModelReply:
        """Deterministic offline stub: finish with a canned text answer."""
        last_user = ""
        for m in messages:
            if m.get("role") == "user":
                last_user = str(m.get("content") or "")
        return ModelReply(
            content=f"[stub-answer] {last_user[:80]}",
            tool_calls=[],
            model="stub",
            usage={"prompt_tokens": 0, "completion_tokens": 0},
        )

    def _openai_reply_stream(
        self,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
    ) -> ModelReply:
        """Streamed chat completion — the only way to measure a true TTFB.

        The non-streaming path returns one JSON blob, so its "first token" is
        indistinguishable from the full response. Streaming lets us timestamp
        the first content/tool-call delta, which is what a latency report
        must report if it claims a first-token number.

        Falls back to the non-streaming path when the provider rejects the
        stream option, so behaviour never regresses on providers without it.
        """
        if self.offline or self._test_double:
            # P02：离线/测试替身网关**禁止联网** —— 联网函数本身截断抛错，
            # 任何绕过 respond() 的调用也会在这里被拦下。
            raise RuntimeError("OFFLINE_GATEWAY：离线/测试替身网关禁止联网（截断调用）")
        if not self.base_url:
            self.base_url = "https://api.openai.com/v1"
        payload: dict[str, Any] = {
            **self._sampling_params(),
            "model": self.model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self.max_output_tokens:
            payload["max_tokens"] = int(self.max_output_tokens)
        if tool_schemas:
            payload["tools"] = [{"type": "function", "function": s} for s in tool_schemas]
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        started = time.perf_counter()
        ttfb_ms: float | None = None
        content_parts: list[str] = []
        finish_reason: str = ""
        tool_acc: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] = {}
        model_name = self.model
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        obj = json.loads(chunk)
                    except json.JSONDecodeError:
                        continue
                    if obj.get("model"):
                        model_name = obj["model"]
                    if obj.get("usage"):
                        usage = obj["usage"]
                    for choice in obj.get("choices") or []:
                        # A15: the stream carries finish_reason on the last
                        # chunk. Without it a truncated answer looks complete.
                        if choice.get("finish_reason"):
                            finish_reason = str(choice["finish_reason"])
                        delta = choice.get("delta") or {}
                        piece = delta.get("content")
                        if piece:
                            if ttfb_ms is None:
                                ttfb_ms = (time.perf_counter() - started) * 1000.0
                            content_parts.append(piece)
                        for tc in delta.get("tool_calls") or []:
                            if ttfb_ms is None:
                                ttfb_ms = (time.perf_counter() - started) * 1000.0
                            slot = tool_acc.setdefault(
                                int(tc.get("index") or 0),
                                {"id": None, "type": "function", "name": "", "arguments": ""},
                            )
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            if tc.get("type"):
                                slot["type"] = tc["type"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += fn["name"]
                            if fn.get("arguments"):
                                slot["arguments"] += fn["arguments"]
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            return ModelReply(error=f"HTTP {exc.code}: {detail}", model=self.model)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return ModelReply(error=f"network: {exc}", model=self.model)

        tool_calls = [
            {
                "id": slot["id"] or f"call_{idx}",
                "type": slot["type"],
                "function": {
                    "name": slot["name"],
                    "arguments": slot["arguments"] or "{}",
                },
            }
            for idx, slot in sorted(tool_acc.items())
            if slot["name"]
        ]
        return ModelReply(
            content="".join(content_parts) or None,
            tool_calls=tool_calls,
            model=model_name,
            usage=_normalize_usage(usage),
            ttfb_ms=ttfb_ms,
            truncated=finish_reason == "length",
            finish_reason=finish_reason,
        )

    def _openai_reply(
        self, messages: list[dict[str, Any]], tool_schemas: list[dict[str, Any]]
    ) -> ModelReply:
        if self.offline or self._test_double:
            # P02：离线/测试替身网关**禁止联网** —— 联网函数本身截断抛错，
            # 任何绕过 respond() 的调用也会在这里被拦下。
            raise RuntimeError("OFFLINE_GATEWAY：离线/测试替身网关禁止联网（截断调用）")
        if not self.base_url:
            self.base_url = "https://api.openai.com/v1"
        payload: dict[str, Any] = {
            **self._sampling_params(),
            "model": self.model,
            "messages": messages,
        }
        if self.max_output_tokens:
            payload["max_tokens"] = int(self.max_output_tokens)
        if tool_schemas:
            payload["tools"] = [
                {"type": "function", "function": s} for s in tool_schemas
            ]
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            return ModelReply(error=f"HTTP {exc.code}: {detail}", model=self.model)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return ModelReply(error=f"network: {exc}", model=self.model)

        choice = (body.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        tool_calls = message.get("tool_calls") or []
        usage = body.get("usage") or {}
        # A15: finish_reason tells us whether we got the WHOLE answer.
        # "length" means the provider hit the token cap and stopped.
        finish_reason = str(choice.get("finish_reason") or "")
        return ModelReply(
            content=message.get("content"),
            tool_calls=tool_calls,
            model=body.get("model") or self.model,
            usage=_normalize_usage(usage),
            truncated=finish_reason == "length",
            finish_reason=finish_reason,
        )
