"""确定性采样控制测试（M2 网关 temperature/seed）。

背景：holdout-002（A13 证据误判被采样触发）、rag-dev-017、rag-dev-009 同根因 ——
模型工具选择是采样。网关默认 temperature=0 + 可选 seed；显式 None 则不发该字段
（兼容不支持该参数的端点）；stub/offline/test-double 不发请求。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from aiyykf.agents.model_gateway import ModelGateway
from aiyykf.core.dependencies import get_model_gateway


class FakeResp:
    status = 200

    def read(self):
        return b'{"choices":[{"message":{"content":"hi"}}],"usage":{"prompt_tokens":1,"completion_tokens":2},"model":"m"}'

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _capture(monkeypatch) -> dict:
    captured: dict = {}

    def fake_urlopen(req, timeout=None):
        captured["data"] = req.data
        return FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    return captured


def _payload(captured: dict) -> dict:
    return json.loads(captured["data"].decode("utf-8"))


def _gw(**kw) -> ModelGateway:
    return ModelGateway(
        api_key="sk-test",
        base_url="https://api.example.com",
        model="m-test",
        **kw,
    )


def test_payload_carries_default_temperature_zero(monkeypatch) -> None:
    """默认确定性：载荷带 temperature=0（工具选择不靠采样）。"""
    captured = _capture(monkeypatch)
    reply = _gw().respond([{"role": "user", "content": "hi"}])
    assert reply.ok
    payload = _payload(captured)
    assert payload["temperature"] == 0
    assert "seed" not in payload  # 未给 seed 不发明


def test_seed_and_temperature_pass_through(monkeypatch) -> None:
    """显式值原样透传（seed=42、temperature=0.2）。"""
    captured = _capture(monkeypatch)
    _gw(temperature=0.2, seed=42).respond([{"role": "user", "content": "hi"}])
    payload = _payload(captured)
    assert payload["temperature"] == 0.2
    assert payload["seed"] == 42


def test_temperature_none_omits_the_field(monkeypatch) -> None:
    """向后兼容：temperature=None（或 seed=None）不加字段 —— 不支持该参数的端点可用。"""
    captured = _capture(monkeypatch)
    _gw(temperature=None, seed=None).respond([{"role": "user", "content": "hi"}])
    payload = _payload(captured)
    assert "temperature" not in payload
    assert "seed" not in payload


def _forbid_network(monkeypatch) -> None:
    def boom(*a, **k):
        raise AssertionError("stub/offline/test-double 不得触网")

    monkeypatch.setattr("urllib.request.urlopen", boom)


def test_stub_never_sends_sampling_params(monkeypatch) -> None:
    _forbid_network(monkeypatch)
    gw = ModelGateway(temperature=0.0, seed=7)  # 无密钥 → stub
    reply = gw.respond([{"role": "user", "content": "hi"}])
    assert reply.ok and reply.model == "stub"


def test_offline_and_test_double_never_send(monkeypatch) -> None:
    _forbid_network(monkeypatch)
    offline = _gw(offline=True, seed=7)
    assert offline.respond([{"role": "user", "content": "hi"}]).model == "stub"
    double = ModelGateway(api_key="sk-test", test_double=True, temperature=0.0)
    assert double.respond([{"role": "user", "content": "hi"}]).model == "stub"


def test_gateway_factory_defaults_are_deterministic(monkeypatch) -> None:
    """get_model_gateway 与评测同默认：temperature=0、seed 不发明。"""
    monkeypatch.delenv("AIYYKF_MODEL_API_KEY", raising=False)
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(runtime_config=None))
    )
    gw = get_model_gateway(request)
    assert gw.temperature == 0.0
    assert gw.seed is None
    captured = _capture(monkeypatch)
    monkeypatch.setenv("AIYYKF_MODEL_API_KEY", "sk-env")
    gw2 = get_model_gateway(request)
    gw2.respond([{"role": "user", "content": "hi"}])
    assert _payload(captured)["temperature"] == 0
