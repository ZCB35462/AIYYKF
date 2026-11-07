"""T04 model gateway: stub vs OpenAI-compatible."""

from __future__ import annotations

from aiyykf.agents.model_gateway import ModelGateway


def test_stub_when_no_api_key() -> None:
    gw = ModelGateway(api_key=None, model="any")
    assert gw.is_stub is True
    reply = gw.respond([{"role": "user", "content": "你好"}])
    assert reply.ok
    assert reply.model == "stub"
    assert reply.content and "stub-answer" in reply.content


def test_openai_payload_shape(monkeypatch) -> None:
    captured = {}

    class FakeResp:
        status = 200

        def read(self):
            return b'{"choices":[{"message":{"content":"hi"}}],"usage":{"prompt_tokens":1,"completion_tokens":2},"model":"m"}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["auth"] = req.get_header("Authorization")
        captured["data"] = req.data
        return FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    gw = ModelGateway(
        api_key="sk-test",
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
    )
    assert gw.is_stub is False
    reply = gw.respond([{"role": "user", "content": "你好"}])
    assert reply.ok
    assert reply.content == "hi"
    assert captured["url"] == "https://api.deepseek.com/chat/completions"
    assert captured["auth"] == "Bearer sk-test"
