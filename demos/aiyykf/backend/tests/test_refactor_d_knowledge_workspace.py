from pathlib import Path
from types import SimpleNamespace

import pytest

from test_refactor_b_ask_resume import app_client, login


def test_library_only_shows_authorized_effective_documents(tmp_path):
    from aiyykf.knowledge.corpus import load_corpus, allowed_documents
    from aiyykf.core.assets import corpus_dir
    from aiyykf.knowledge.versions import resolve_applicable, version_identity
    client, store = app_client(tmp_path)
    login(client)
    response = client.get("/api/knowledge/library?as_of=2026-02-10")
    assert response.status_code == 200
    who = store._load_identity("ops_east")
    expected = {version_identity(v.doc) for v in resolve_applicable(allowed_documents(SimpleNamespace(identity=who), load_corpus(corpus_dir())), "2026-02-10")
                if v.doc.status not in {"retired", "withdrawn", "draft", "candidate"}}
    assert {d["version_id"] for d in response.json()["documents"]} == expected
    assert "source_path" not in response.text and "read_scopes" not in response.text


def test_full_document_is_version_bound_and_has_heading_segments(tmp_path):
    client, _ = app_client(tmp_path)
    login(client)
    items = client.get("/api/knowledge/library?as_of=2026-02-10").json()["documents"]
    doc = items[0]
    response = client.get(f"/api/knowledge/library/{doc['version_id']}", params={"as_of": "2026-02-10", "content_hash": doc["content_hash"]})
    assert response.status_code == 200
    body = response.json()
    assert body["body"] and body["sections"]
    assert body["version_id"] == doc["version_id"]
    assert all("start" in s and "text" in s for s in body["sections"])
    assert client.get(f"/api/knowledge/library/{doc['version_id']}", params={"as_of": "2026-02-10", "content_hash": "changed"}).status_code == 409


def test_no_scope_unknown_ids_and_invalid_dates_are_safe(tmp_path):
    client, store = app_client(tmp_path)
    login(client)
    assert client.get("/api/knowledge/library?as_of=not-a-date").status_code == 422
    assert client.get("/api/knowledge/library/unknown@1").status_code == 404
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET doc_scopes='' WHERE user_id='ops_east'")
    conn.commit()
    assert client.get("/api/knowledge/library").status_code == 403
    assert client.get("/api/knowledge/library/POL-LEAVE@1.0").status_code == 404


def test_guidance_reuses_same_retrieval_and_discards_invented_items(monkeypatch):
    from aiyykf.knowledge.procedure import extract_procedure
    from aiyykf.agents.model_gateway import ModelReply
    base = {"answer": "原文", "mode": "answered", "citations": [{"doc_id": "policy", "version": "1", "chunk_id": "c"}],
        "retrieved": [{"doc_id": "policy", "chunk_id": "c", "snippet": "须提交医疗机构证明。"}],
        "context_manifest": [{"doc_id": "policy", "chunk_id": "c", "version_id": "policy@1", "text": "须提交医疗机构证明。"}],
        "dependencies": [{"version_id": "policy@1", "content_hash": "h"}]}
    gateway = SimpleNamespace(is_stub=False, respond=lambda *a, **k: ModelReply(content='{"materials":[{"text":"医疗机构证明","citation":1},{"text":"护照复印件","citation":1}]}', model="test"))
    def forbidden(*args, **kwargs):
        pytest.fail("must not retrieve a second time")
    monkeypatch.setattr("aiyykf.knowledge.procedure.answer_policy_question", forbidden)
    result = extract_procedure("需要什么材料", Path("unused"), gateway=gateway, base_result=base, strict_grounding=True)
    assert [m["text"] for m in result["materials"]] == ["医疗机构证明"]


def test_ask_automatically_includes_grounded_guidance_and_date(tmp_path, monkeypatch):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    seen = []
    base = {"answer": "请提交证明", "mode": "answered", "citations": [], "retrieved": [], "dependencies": [], "version_context": {"resolved_as_of": "2026-02-10"}}
    monkeypatch.setattr("aiyykf.api.knowledge.answer_policy_question", lambda *a, **k: seen.append(k["as_of"]) or base)
    def extraction(*args, **kwargs):
        assert kwargs["base_result"] is base
        return {"mode": "structured", "steps": [], "materials": [{"text": "证明", "doc_id": "p", "chunk_id": "c", "version_id": "p@1", "citation": 1}]}
    monkeypatch.setattr("aiyykf.knowledge.procedure.extract_procedure", extraction)
    response = client.post("/api/knowledge/ask", headers={"X-CSRF-Token": csrf}, json={"question": "病假需要什么材料？", "as_of": "2026-02-10", "use_real_model": False})
    assert response.status_code == 200
    assert response.json()["guidance"]["materials"][0]["text"] == "证明"
    assert seen == ["2026-02-10"]
    assert response.json()["history_saved"]


def test_historical_date_selects_its_own_version_and_unknown_is_not_disclosed(tmp_path, monkeypatch):
    from test_m0_knowledge_versions import _doc
    client, _ = app_client(tmp_path)
    login(client)
    old = _doc("policy", "1", effective_range="2025-01-01/2025-12-31")
    current = _doc("policy", "2", effective_range="2026-01-01/2026-12-31")
    restricted = _doc("secret", "1", read_scopes=("security",))
    monkeypatch.setattr("aiyykf.knowledge.library.load_corpus", lambda *args: [old, current, restricted])
    assert [d["version_id"] for d in client.get("/api/knowledge/library?as_of=2025-06-01").json()["documents"]] == ["policy@1"]
    assert [d["version_id"] for d in client.get("/api/knowledge/library?as_of=2026-06-01").json()["documents"]] == ["policy@2"]
    assert client.get("/api/knowledge/library/policy@1?as_of=2026-06-01").status_code == 404
    secret = client.get("/api/knowledge/library/secret@1?as_of=2026-06-01")
    unknown = client.get("/api/knowledge/library/unknown@1?as_of=2026-06-01")
    assert secret.status_code == unknown.status_code == 404
    assert secret.json() == unknown.json()


def test_guidance_failure_keeps_cited_answer_and_single_retrieval(tmp_path, monkeypatch):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    calls = []
    def answer(*args, **kwargs):
        calls.append(1)
        return {"answer": "已核验的回答", "mode": "answered", "citations": [], "retrieved": [], "dependencies": [], "version_context": {}}
    def broken(*args, **kwargs):
        raise RuntimeError("extraction failed")
    monkeypatch.setattr("aiyykf.api.knowledge.answer_policy_question", answer)
    monkeypatch.setattr("aiyykf.knowledge.procedure.extract_procedure", broken)
    response = client.post("/api/knowledge/ask", json={"question": "需要什么材料", "use_real_model": False}, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert response.json()["answer"] == "已核验的回答"
    assert response.json()["guidance"] is None
    assert calls == [1]


def test_library_does_not_expose_doc_metadata_for_locked_user(tmp_path):
    client, store = app_client(tmp_path)
    login(client)
    items = client.get("/api/knowledge/library").json()["documents"]
    assert items
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET doc_scopes='' WHERE user_id='ops_east'")
    conn.commit()
    response = client.get(f"/api/knowledge/library/{items[0]['version_id']}")
    assert response.status_code == 404
    assert items[0]["title"] not in response.text


def test_guidance_cannot_depend_on_a_retrieved_but_uncited_document():
    from aiyykf.knowledge.procedure import extract_procedure
    from aiyykf.agents.model_gateway import ModelReply
    base = {"answer": "引用正文", "mode": "answered", "citations": [],
        "retrieved": [{"doc_id": "other", "chunk_id": "c", "snippet": "须提交身份证明"}],
        "context_manifest": [{"doc_id": "other", "chunk_id": "c", "version_id": "other@1", "text": "须提交身份证明"}]}
    gateway = SimpleNamespace(is_stub=False, respond=lambda *a, **k: ModelReply(content='{"materials":[{"text":"身份证明","citation":1}]}', model="test"))
    result = extract_procedure("需要什么材料", Path("unused"), gateway=gateway, base_result=base, strict_grounding=True)
    assert result["materials"] == []


def test_default_ask_date_matches_shanghai_library_date(tmp_path, monkeypatch):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    seen = []
    monkeypatch.setattr("aiyykf.api.knowledge.answer_policy_question", lambda *a, **k: seen.append(k["as_of"]) or
        {"answer": "答复", "mode": "answered", "citations": [], "retrieved": [], "version_context": {}})
    expected = client.get("/api/knowledge/library").json()["resolved_as_of"]
    response = client.post("/api/knowledge/ask", json={"question": "请假规定", "use_real_model": False}, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert seen == [expected]
    assert response.json()["as_of"] == expected
