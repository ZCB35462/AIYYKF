"""Model gateway: OpenAI-compatible + offline stub (T04)."""

from __future__ import annotations

import json
import os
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

    @property
    def ok(self) -> bool:
        return self.error is None


class ModelGateway:
    """Text model client. Stub mode when no API key configured."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.api_key = api_key or os.environ.get("AIYYKF_MODEL_API_KEY")
        self.base_url = (base_url or os.environ.get("AIYYKF_MODEL_BASE_URL") or "").rstrip(
            "/"
        )
        self.model = model or os.environ.get("AIYYKF_MODEL_NAME") or "stub"
        self.timeout = timeout

    @property
    def is_stub(self) -> bool:
        return not self.api_key

    def respond(
        self,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]] | None = None,
        *,
        deadline: float | None = None,
    ) -> ModelReply:
        if self.is_stub:
            return self._stub_reply(messages, tool_schemas or [])
        return self._openai_reply(messages, tool_schemas or [])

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

    def _openai_reply(
        self, messages: list[dict[str, Any]], tool_schemas: list[dict[str, Any]]
    ) -> ModelReply:
        if not self.base_url:
            self.base_url = "https://api.openai.com/v1"
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
        }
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
        return ModelReply(
            content=message.get("content"),
            tool_calls=tool_calls,
            model=body.get("model") or self.model,
            usage={
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "completion_tokens": int(usage.get("completion_tokens") or 0),
            },
        )
