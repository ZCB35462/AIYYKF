"""错误响应体必须落服务端日志（fail-loud 可诊断）。

背景：/api/knowledge/ask 的 503（体检门禁阻断项）与 /api/assistant/ask 的
400（UNSUPPORTED_TOPIC）只回给客户端，服务端日志只剩访问行状态码，
事后无法诊断 —— _err 返回前必须把安全错误体（code/message/safe_details）
写进 `aiyykf.api.error` 日志（stderr → 容器日志）。
"""

from __future__ import annotations

import importlib
import json
import logging

import pytest


@pytest.mark.parametrize("module_name", ["assistant", "knowledge", "analysis"])
def test_err_logs_response_body(caplog, module_name: str) -> None:
    mod = importlib.import_module(f"aiyykf.api.{module_name}")
    with caplog.at_level(logging.WARNING, logger="aiyykf.api.error"):
        resp = mod._err("TEST_CODE", "测试错误消息", 400)
    assert resp.status_code == 400
    assert "TEST_CODE" in caplog.text
    assert "测试错误消息" in caplog.text


def test_knowledge_err_logs_blocking_details(caplog) -> None:
    """503 门禁的阻断项必须进日志 —— 当初 697 字节的 body 就丢在这里。"""
    from aiyykf.api.knowledge import _err

    blocking = [{"code": "KB-001", "name": "索引不一致", "detail": "982≠0", "rationale": "两路索引块数不一致"}]
    with caplog.at_level(logging.WARNING, logger="aiyykf.api.error"):
        _err(
            "KNOWLEDGE_HEALTH_FAILED",
            "知识库体检未通过（1 条阻断级问题），已拒答以避免返回不可信内容",
            503,
            blocking=blocking,
        )
    assert "KNOWLEDGE_HEALTH_FAILED" in caplog.text
    assert "KB-001" in caplog.text
    assert "索引不一致" in caplog.text
    # 日志行里的 body 是合法 JSON（便于 grep/jq 事后解析）
    line = next(r for r in caplog.records if "KNOWLEDGE_HEALTH_FAILED" in r.getMessage())
    body_json = line.getMessage().split("body=", 1)[1]
    body = json.loads(body_json)
    assert body["error"]["code"] == "KNOWLEDGE_HEALTH_FAILED"
    assert body["error"]["safe_details"]["blocking"] == blocking
