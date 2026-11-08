"""截断的答案不是答案（A15）。

实测（真实模型，2026-11-08）：

  max_tokens=2048，finish_reason=length，
  completion_tokens=2048，其中 reasoning_tokens=1860 ——
  留给正文的只有约 190 token，答案在第二节就断了。

而网关**从来不看 finish_reason**，所以半截答案被当成完整答案返回：
用户看到摘要和表格，然后没了 —— 既没有④推演，也没有⑤追问，也没有⑥口径，
更没有任何「这里被截断了」的提示。

Playwright 的 probe-sixcard 就是这么失败的：等 180 秒等不到 ⑤。

本文件盯住两件事：

  · 截断**必须**能被认出来（不是靠猜内容像不像完整的）
  · 截断**必须**被拒绝返回，而不是当成完整答案
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from aiyykf.agents.model_gateway import ModelGateway, ModelReply


def _fake_completion(finish_reason: str, content: str = "半截答案") -> dict:
    """A provider response as the gateway would receive it."""
    return {
        "model": "fake-model",
        "choices": [
            {
                "finish_reason": finish_reason,
                "message": {"content": content, "tool_calls": None},
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2048, "total_tokens": 2058},
    }


class _StubResponse:
    """Minimal file-like object for urlopen."""

    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> "_StubResponse":
        return self

    def __exit__(self, *exc) -> bool:
        return False


@pytest.fixture()
def stub_open(monkeypatch: pytest.MonkeyPatch):
    """Replace urlopen with a stub that replays a chosen payload."""
    state = {"payload": _fake_completion("stop")}

    def _fake_urlopen(req, timeout=None):
        return _StubResponse(state["payload"])

    monkeypatch.setattr("aiyykf.agents.model_gateway.urllib.request.urlopen", _fake_urlopen)
    return state


def test_a_complete_reply_is_not_truncated(stub_open) -> None:
    gateway = ModelGateway(api_key="k", base_url="https://example.test", model="m")
    reply = gateway.respond([{"role": "user", "content": "hi"}], [])
    assert reply.ok
    assert reply.truncated is False
    assert reply.finish_reason == "stop"


def test_finish_reason_length_marks_the_reply_truncated(stub_open) -> None:
    """finish_reason=length 就是被 token 上限切断的。"""
    stub_open["payload"] = _fake_completion("length")
    gateway = ModelGateway(api_key="k", base_url="https://example.test", model="m")
    reply = gateway.respond([{"role": "user", "content": "hi"}], [])
    assert reply.ok  # 不是网络错误，是内容不完整
    assert reply.truncated is True
    assert reply.finish_reason == "length"


def test_a_truncated_reply_still_carries_its_content(stub_open) -> None:
    """截断的部分内容不能丢 —— 排查要用。"""
    stub_open["payload"] = _fake_completion("length", "【结论摘要】半截")
    gateway = ModelGateway(api_key="k", base_url="https://example.test", model="m")
    reply = gateway.respond([{"role": "user", "content": "hi"}], [])
    assert reply.content == "【结论摘要】半截"


def test_other_finish_reasons_are_not_truncation(stub_open) -> None:
    """"tool_calls" / "content_filter" 不是长度截断。"""
    for reason in ("tool_calls", "stop", "content_filter"):
        stub_open["payload"] = _fake_completion(reason)
        gateway = ModelGateway(api_key="k", base_url="https://example.test", model="m")
        reply = gateway.respond([{"role": "user", "content": "hi"}], [])
        assert reply.truncated is False, reason


def test_missing_finish_reason_is_not_truncation(stub_open) -> None:
    """有些 provider 不返回 finish_reason —— 那不能当成截断。"""
    payload = _fake_completion("stop")
    del payload["choices"][0]["finish_reason"]
    stub_open["payload"] = payload
    gateway = ModelGateway(api_key="k", base_url="https://example.test", model="m")
    reply = gateway.respond([{"role": "user", "content": "hi"}], [])
    assert reply.truncated is False
