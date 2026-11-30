from types import SimpleNamespace

from aiyykf.agents.model_gateway import ModelReply
from aiyykf.core.assets import corpus_dir
from aiyykf.knowledge.answer import answer_policy_question

QUESTION = '已批的年休假尚未休，想取消，需要谁同意，天数会返还吗？'


def gateway(content, **kwargs):
    return SimpleNamespace(is_stub=False, execution_kind='test-double', respond=lambda *a, **k: ModelReply(content=content, model='offline-replay', **kwargs))


def ranked_candidates(monkeypatch, *, apply_topic_filter=False):
    # Pin the five saved candidates rather than relying on BM25 tie order.
    from aiyykf.knowledge.answer import _chunks_for
    from aiyykf.knowledge.corpus import load_corpus
    from aiyykf.knowledge.pipeline import RetrievedChunk
    chunks = {c.chunk_id: c for c in _chunks_for(load_corpus(corpus_dir()))}
    keys = ['POL-LEAVE-002#6', 'POL-LEAVE-002#3', 'POL-SALES-007#3', 'POL-COMPANY-001#4', 'POL-DATA-009#2']
    hits = [RetrievedChunk(chunk_id=k, doc_id=chunks[k].doc_id, text=chunks[k].text,
        score=1/(i+1), score_kind='rrf', mode='E2', profile_id='replay', embedding_profile='test', rerank_profile=None)
        for i, k in enumerate(keys)]
    monkeypatch.setattr('aiyykf.knowledge.answer.hybrid_retrieve', lambda *a, **k: hits)
    if not apply_topic_filter:
        # Isolate post-generation numbering from the separately tested topic selection stage.
        monkeypatch.setattr('aiyykf.knowledge.answer._topic_context', lambda question, hits, by_doc: hits)
    return keys


def test_used_sources_are_compacted_without_losing_candidate_audit(monkeypatch):
    keys = ranked_candidates(monkeypatch)
    result = answer_policy_question(QUESTION, corpus_dir(), as_of='2026-11-25',
        model_gateway=gateway('须主管确认[2]，开始日前撤销额度退回[1]。助手不代提交[4]。'))
    assert len(result['citations']) == 3
    assert [c['chunk_id'] for c in result['citations']] == [keys[0], keys[1], keys[3]]
    assert '不代提交[3]' in result['answer'] and '[4]' not in result['answer']
    assert [c['chunk_id'] for c in result['retrieved']] == [keys[0], keys[1], keys[3]]
    assert len(result['context_manifest']) == 5
    assert len(result['dependencies']) == 4  # Full generation dependencies stay conservative.


def test_guidance_uses_renumbered_source_identity(monkeypatch):
    from aiyykf.knowledge.procedure import extract_procedure
    ranked_candidates(monkeypatch)
    base = answer_policy_question(QUESTION, corpus_dir(), as_of='2026-11-25',
        model_gateway=gateway('须主管确认[2]，额度退回[1]。助手不代提交[4]。'))
    import json
    result = extract_procedure('怎么办理', corpus_dir(), base_result=base, strict_grounding=True,
        gateway=gateway(json.dumps({'steps': [{'text': '知识助手不代为提交审批', 'citation': 3}], 'materials': []}, ensure_ascii=False)))
    assert len(result['steps']) == 1
    assert result['steps'][0]['citation'] == 3
    assert result['steps'][0]['doc_id'] == base['citations'][2]['doc_id'] == 'POL-COMPANY-001'


def test_api_persists_compact_sources_and_correct_reference_numbers(tmp_path, monkeypatch):
    from test_refactor_b_ask_resume import app_client
    from aiyykf.core.dependencies import get_model_gateway
    ranked_candidates(monkeypatch)
    client, _ = app_client(tmp_path)
    client.app.dependency_overrides[get_model_gateway] = lambda: gateway('须主管确认[2]，额度退回[1]。助手不代提交[4]。')
    auth = client.post('/api/auth/login', json={'username': 'demo', 'password': 'demo'})
    body = client.post('/api/knowledge/ask', headers={'X-CSRF-Token': auth.json()['csrf_token']},
        json={'question': QUESTION, 'as_of': '2026-11-25'}).json()
    assert len(body['citations']) == 3 and '不代提交[3]' in body['answer']
    saved = client.get('/api/results/' + body['result_id'])
    assert saved.status_code == 200
    assert saved.json()['result']['citations'] == body['citations']
    assert saved.json()['result']['answer'] == body['answer']
    messages = client.get('/api/threads/' + body['thread_id'] + '/messages')
    assert messages.status_code == 200 and messages.json()['messages'][-1]['content'] == body['answer']


def test_out_of_range_reference_falls_back_to_source_excerpts():
    result = answer_policy_question(QUESTION, corpus_dir(), as_of='2026-11-25',
        model_gateway=gateway('已帮你取消，主管确认[999]。'))
    assert result['answer'].startswith('根据制度库检索到的相关条款')
    assert '[999]' not in result['answer'] and '已帮你取消' not in result['answer']


def test_no_markers_keeps_all_sources_instead_of_guessing():
    result = answer_policy_question(QUESTION, corpus_dir(), as_of='2026-11-25',
        model_gateway=gateway('须主管确认，开始日前撤销额度退回。'))
    assert len(result['citations']) == len(result['retrieved']) == len(result['context_manifest'])


def test_truncated_generation_is_not_treated_as_complete_citation_selection():
    result = answer_policy_question(QUESTION, corpus_dir(), as_of='2026-11-25',
        model_gateway=gateway('主管确认[2]，然后', truncated=True, finish_reason='length'))
    assert result['answer'].startswith('根据制度库检索到的相关条款')
