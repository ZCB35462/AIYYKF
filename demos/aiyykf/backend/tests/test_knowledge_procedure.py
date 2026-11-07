"""Structured procedure extraction (steps + materials) from policy corpus.

The model proposes; the program validates: every item must cite a retrieved
chunk index; out-of-range citations are dropped; unparseable model output
falls back to the plain extractive answer. Stub gateways never pretend to
extract — they return retrieval citations with mode=stub.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.knowledge.procedure import extract_procedure
from aiyykf.main import create_app

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"
QUESTION = "请病假连续两天需要什么材料？"


class FakeGateway(ModelGateway):
    """Real class, scripted reply — no network, tool_calls unused here."""

    def __init__(self, content: str | None, error: str | None = None) -> None:
        super().__init__(api_key="sk-fake", base_url="http://127.0.0.1:1/v1")
        self._content = content
        self._error = error
        self.calls: list[list[dict[str, Any]]] = []

    def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:  # type: ignore[override]
        self.calls.append(messages)
        return ModelReply(content=self._content, error=self._error, model="fake")


def _ok_json(steps: list[dict], materials: list[dict]) -> str:
    return json.dumps({"steps": steps, "materials": materials}, ensure_ascii=False)


# --- unit: extraction pipeline ---------------------------------------------


def test_stub_gateway_returns_stub_mode_with_citations() -> None:
    out = extract_procedure(QUESTION, CORPUS_DIR, gateway=None)
    assert out["mode"] == "stub"
    assert out["used_stub_model"] is True
    assert out["steps"] == [] and out["materials"] == []
    assert out["citations"], "retrieval citations must still be present"
    assert out["answer"]


def test_structured_extraction_resolves_citation_to_doc() -> None:
    gw = FakeGateway(
        _ok_json(
            steps=[{"text": "提交病假申请并附医疗证明", "citation": 1}],
            materials=[{"text": "医疗机构证明或挂号缴费凭证", "citation": 1}],
        )
    )
    out = extract_procedure(QUESTION, CORPUS_DIR, gateway=gw)
    assert out["mode"] == "structured"
    assert out["used_stub_model"] is False
    first_doc = out["citations"][0]["doc_id"]
    for item in out["steps"] + out["materials"]:
        assert item["citation"] == 1
        assert item["doc_id"] == first_doc
        assert item["chunk_id"]
    # prompt numbered the retrieved chunks and forbade outside knowledge
    prompt = gw.calls[0][-1]["content"]
    assert "[1]" in prompt and QUESTION in prompt


def test_out_of_range_citations_are_dropped() -> None:
    gw = FakeGateway(
        _ok_json(
            steps=[{"text": "有效步骤", "citation": 1}, {"text": "越界步骤", "citation": 99}],
            materials=[{"text": "无编号材料", "citation": "abc"}],
        )
    )
    out = extract_procedure(QUESTION, CORPUS_DIR, gateway=gw)
    assert out["mode"] == "structured"
    assert [s["text"] for s in out["steps"]] == ["有效步骤"]
    assert out["materials"] == []


def test_garbage_model_output_falls_back_to_text_answer() -> None:
    gw = FakeGateway("抱歉，我无法以该格式输出。")
    out = extract_procedure(QUESTION, CORPUS_DIR, gateway=gw)
    assert out["mode"] == "fallback_text"
    assert out["steps"] == [] and out["materials"] == []
    assert out["answer"]


def test_empty_extraction_means_no_procedure() -> None:
    gw = FakeGateway(_ok_json(steps=[], materials=[]))
    out = extract_procedure(QUESTION, CORPUS_DIR, gateway=gw)
    assert out["mode"] == "no_procedure"
    assert out["answer"]


def test_gateway_error_falls_back() -> None:
    gw = FakeGateway(None, error="HTTP 500: boom")
    out = extract_procedure(QUESTION, CORPUS_DIR, gateway=gw)
    assert out["mode"] == "fallback_text"


# --- HTTP: /api/knowledge/procedure ----------------------------------------


def _app(tmp_path: Path) -> TestClient:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.corpus_dir = CORPUS_DIR
    return TestClient(app)


def test_procedure_endpoint_stub_default(tmp_path: Path) -> None:
    with _app(tmp_path) as client:
        r = client.post(
            "/api/auth/login",
            json={"username": "ops_east", "password": "demo-ops-east"},
        )
        csrf = r.json()["csrf_token"]
        resp = client.post(
            "/api/knowledge/procedure",
            headers={"X-CSRF-Token": csrf},
            json={"question": QUESTION},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        # test env has no model key → resolved gateway is stub → honest stub mode
        assert body["mode"] == "stub"
        assert body["used_stub_model"] is True
        assert body["citations"]
        assert "SELECT" not in resp.text


def test_procedure_endpoint_requires_csrf(tmp_path: Path) -> None:
    client = _app(tmp_path)
    client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    r = client.post("/api/knowledge/procedure", json={"question": QUESTION})
    assert r.status_code in (401, 403)


def test_out_of_scope_question_short_circuits_before_model() -> None:
    """D-03: the relevance gate refuses before any model call — extraction
    must not dress weakly-related hits up as steps/materials."""
    gw = FakeGateway(_ok_json(steps=[{"text": "x", "citation": 1}], materials=[]))
    out = extract_procedure("公司食堂这周菜单是什么？", CORPUS_DIR, gateway=gw)
    assert out["mode"] == "no_answer"
    assert out["steps"] == [] and out["materials"] == []
    assert out["citations"] == []
    assert gw.calls == [], "model must not be invoked for out-of-scope questions"
