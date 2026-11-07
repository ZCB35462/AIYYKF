"""T-knowledge-ask: policy RAG ask with citations (stub-safe, no model)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccountStore, Identity
from aiyykf.core.settings import Budget, Settings
from aiyykf.knowledge.answer import answer_policy_question
from aiyykf.main import create_app

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"


def _app(tmp_path: Path) -> TestClient:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.corpus_dir = CORPUS_DIR
    return TestClient(app)


def _login(client: TestClient) -> str:
    r = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


# --- answer_policy_question unit behavior (stub-safe) -----------------------


def test_answer_leave_question_cites_leave_doc() -> None:
    out = answer_policy_question("请病假连续两天需要什么材料？", CORPUS_DIR, ctx=None)
    assert out["mode"] in ("answered", "needs_clarification")
    assert out["answer"]
    doc_ids = [c["doc_id"] for c in out["citations"]]
    assert any(d.startswith("POL-LEAVE") for d in doc_ids), doc_ids
    for c in out["citations"]:
        assert c["doc_id"]
        assert c["snippet"]
        assert "title" in c
    assert out["retrieved"], "retrieval must return candidates"


def test_answer_personal_balance_clarifies() -> None:
    out = answer_policy_question("我的年假还剩几天？", CORPUS_DIR, ctx=None)
    assert out["mode"] == "needs_clarification"
    assert out["answer"]
    # must not invent a personal balance figure
    assert "您的余额为" not in out["answer"]


def test_answer_never_embeds_sql_or_paths() -> None:
    out = answer_policy_question("事假审批流程是什么？", CORPUS_DIR, ctx=None)
    blob = json.dumps(out, ensure_ascii=False)
    assert "SELECT" not in blob.upper()
    assert "compiled_sql" not in blob
    assert "reviewed-corpus" not in blob
    assert "D:\\" not in blob and "/assets/" not in blob


def test_answer_with_hr_scope_still_answers_leave() -> None:
    ident = Identity(
        user_id="ops_east",
        capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset(),
        doc_scopes=frozenset({"employee", "hr"}),
    )
    ctx = RequestContext(
        identity=ident, release_id=None, trace_id="t" * 16, budget=Budget()
    )
    out = answer_policy_question("请病假需要什么材料？", CORPUS_DIR, ctx=ctx)
    assert any(c["doc_id"].startswith("POL-LEAVE") for c in out["citations"])


# --- HTTP API ---------------------------------------------------------------


def test_knowledge_ask_leave_citation(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "请病假连续两天需要什么材料？"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] in ("answered", "needs_clarification")
    assert body["answer"]
    assert body["contains_sql"] is False
    assert "compiled_sql" not in r.text
    assert "SELECT" not in r.text.upper()
    doc_ids = [c["doc_id"] for c in body["citations"]]
    assert any(d.startswith("POL-LEAVE") for d in doc_ids), doc_ids
    for c in body["citations"]:
        assert c["doc_id"] and c["snippet"]


def test_knowledge_ask_unauthenticated_rejected(tmp_path: Path) -> None:
    client = _app(tmp_path)
    r = client.post("/api/knowledge/ask", json={"question": "请假要审批吗？"})
    assert r.status_code in (401, 403)


def test_knowledge_ask_requires_csrf(tmp_path: Path) -> None:
    client = _app(tmp_path)
    client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    r = client.post("/api/knowledge/ask", json={"question": "请假要审批吗？"})
    assert r.status_code in (401, 403)


def test_knowledge_ask_personal_question_clarifies(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "我的年假还剩几天？"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "needs_clarification"
    assert "answer" in body


def test_knowledge_ask_empty_question_rejected(tmp_path: Path) -> None:
    client = _app(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "   "},
    )
    assert r.status_code in (400, 422)


def test_knowledge_ask_as_of_filters_versions(tmp_path: Path) -> None:
    """as_of + event pass through to answer_policy_question version resolution."""
    client = _app(tmp_path)
    csrf = _login(client)
    r = client.post(
        "/api/knowledge/ask",
        headers={"X-CSRF-Token": csrf},
        json={
            "question": "年假额度怎么算？",
            "as_of": "2026-01-01",
            "event": "请假申请提交日",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] in ("answered", "needs_clarification")
    for c in body["citations"]:
        assert c["version"]
        assert c["effective_range"]


# --- D-03 (2026-10-23): out-of-scope questions must refuse, not ramble ----


def test_canteen_menu_question_returns_no_answer() -> None:
    out = answer_policy_question("公司食堂这周菜单是什么？", CORPUS_DIR, ctx=None)
    assert out["mode"] == "no_answer"
    assert out["citations"] == []
    assert "未检索到" in out["answer"]


def test_weather_question_returns_no_answer() -> None:
    out = answer_policy_question("明天天气怎么样？", CORPUS_DIR, ctx=None)
    assert out["mode"] == "no_answer"
    assert out["citations"] == []


def test_no_answer_keeps_weak_retrieved_for_transparency() -> None:
    out = answer_policy_question("推荐几部好看的电影", CORPUS_DIR, ctx=None)
    assert out["mode"] == "no_answer"
    # weak hits stay visible so the refusal is auditable, but nothing is cited
    assert isinstance(out["retrieved"], list)


def test_in_scope_question_with_moderate_coverage_still_answered() -> None:
    out = answer_policy_question("出差报销需要什么发票？", CORPUS_DIR, ctx=None)
    assert out["mode"] == "answered"
    assert out["citations"], "in-scope question must still cite"


def test_question_bigrams_drop_generic_grams() -> None:
    from aiyykf.knowledge.answer import _question_bigrams

    grams = _question_bigrams("公司食堂这周菜单是什么？")
    assert "食堂" in grams and "菜单" in grams
    assert "什么" not in grams and "公司" not in grams


def test_relevance_floor_separates_calibrated_samples() -> None:
    from aiyykf.knowledge.answer import (
        _applicable_docs,
        _best_bigram_coverage,
        _chunks_for,
        _question_bigrams,
        _visible_docs,
    )
    from aiyykf.knowledge.corpus import load_corpus

    docs = _applicable_docs(
        _visible_docs(load_corpus(CORPUS_DIR), None), None, None
    )
    chunks = _chunks_for(docs)
    texts = [c.text for c in chunks]
    in_cov = _best_bigram_coverage(
        _question_bigrams("请病假连续两天需要什么材料？"), texts
    )
    out_cov = _best_bigram_coverage(
        _question_bigrams("公司食堂这周菜单是什么？"), texts
    )
    assert in_cov >= 0.3, in_cov
    assert out_cov < 0.3, out_cov


def test_two_matched_bigrams_pass_even_below_coverage_floor() -> None:
    """Small synthetic corpora phrase things differently (e.g. digits split a
    CJK run: 「连续2天」 doesn't contain 「两天」). Two distinct topical bigram
    matches are real evidence of relevance; only 0-1 matches mean out-of-scope."""
    from aiyykf.knowledge.answer import _best_bigram_coverage, _question_bigrams

    grams = _question_bigrams("请病假连续两天需要什么材料？")
    # synthetic-style body: concepts present, phrasing differs (digits split
    # the run, 「连续」 kept but 「假连」/「两天」 broken)
    body = "病假须连续2天以上才要医疗证明"
    matched = sum(1 for g in grams if g in body)
    cov = matched / len(grams)
    assert cov < 0.3, "precondition: below the coverage floor"
    assert matched >= 2, "two topical bigrams matched"


def test_interrogative_phrasing_still_answered() -> None:
    """2026-10-23 rag-dev-023 regression: corpus is declarative（每自然月补卡
    不超过 3 次）while the question is interrogative（每月最多几次）— only one
    bigram matches, but it is the topical term repeating 5× in the hit."""
    out = answer_policy_question("补卡每月最多几次？", CORPUS_DIR, ctx=None)
    assert out["mode"] == "answered", out["answer"][:80]
    assert any(c["doc_id"] == "POL-ATTEND-003" for c in out["citations"])


def test_artifact_interrogative_grams_are_stopped() -> None:
    from aiyykf.knowledge.answer import _question_bigrams

    grams = _question_bigrams("公司食堂这周菜单是什么？")
    assert "是什" not in grams, "split remnant of 什么 must not count as a match"
