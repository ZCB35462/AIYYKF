from dataclasses import replace
from types import SimpleNamespace

from aiyykf.agents.model_gateway import ModelReply
from aiyykf.core.assets import corpus_dir
from aiyykf.knowledge.answer import answer_policy_question, _topic_context
from aiyykf.knowledge.corpus import load_corpus
from aiyykf.knowledge.pipeline import RetrievedChunk
from test_used_policy_citations import ranked_candidates

QUESTION = '已批的年休假尚未休，想取消，需要谁同意，天数会返还吗？'


def hit(doc, key, text):
    return RetrievedChunk(chunk_id=key, doc_id=doc.doc_id, text=text, score=1,
        score_kind='rrf', mode='E2', profile_id='test', embedding_profile=None, rerank_profile=None)


def test_saved_cancellation_ranking_only_sends_leave_rules_to_generator(monkeypatch):
    ranked_candidates(monkeypatch, apply_topic_filter=True)
    seen = []
    gateway = SimpleNamespace(is_stub=False, respond=lambda messages: seen.extend(messages) or
        ModelReply(content='已批年假取消须主管确认[2]；开始日前额度退回[1]。', model='offline-replay'))
    result = answer_policy_question(QUESTION, corpus_dir(), as_of='2026-11-25', model_gateway=gateway)
    assert result['mode'] == 'answered'
    assert {m['doc_id'] for m in result['context_manifest']} == {'POL-LEAVE-002'}
    assert len(result['context_manifest']) == 2
    text = seen[-1]['content']
    assert '主管确认' in text and '额度退回' in text
    assert all(name not in text for name in ('POL-SALES-007', 'POL-DATA-009', 'POL-COMPANY-001'))
    assert result['limitations'] == [{'reason': 'title_topic_filter', 'dropped_blocks': 3}]


def test_no_title_topic_retains_semantic_candidates():
    docs = load_corpus(corpus_dir())
    doc = next(d for d in docs if d.doc_id == 'POL-LEAVE-002')
    hits = [hit(doc, 'a', '病假医疗证明'), hit(doc, 'b', '审批')]
    assert _topic_context('身体不舒服两天要交什么凭据？', hits, {d.doc_id: d for d in docs}) == hits


def test_explicit_document_reference_preserves_cross_policy_prerequisite():
    docs = load_corpus(corpus_dir())
    leave = next(d for d in docs if d.doc_id == 'POL-LEAVE-002')
    other = next(d for d in docs if d.doc_id == 'POL-DATA-009')
    leave = replace(leave, body=leave.body + '\n跨部门审批参见 POL-DATA-009。')
    hits = [hit(leave, 'a', '取消须主管确认'), hit(other, 'b', '跨部门审批要求')]
    assert _topic_context('休假取消需要谁同意？', hits, {d.doc_id: d for d in [leave, other]}) == hits


def test_multiple_topics_keep_both_policies_and_supporting_topic_text():
    docs = load_corpus(corpus_dir())
    leave = next(d for d in docs if d.doc_id == 'POL-LEAVE-002')
    expense = next(d for d in docs if d.doc_id == 'POL-EXPENSE-004')
    company = next(d for d in docs if d.doc_id == 'POL-COMPANY-001')
    hits = [hit(leave, 'a', '主管确认'), hit(expense, 'b', '发票要求'), hit(company, 'c', '休假人员的代理审批要求')]
    assert _topic_context('休假和报销的审批要求分别是什么？', hits, {d.doc_id: d for d in [leave, expense, company]}) == hits


def test_second_subject_does_not_need_to_appear_in_a_document_title():
    docs = load_corpus(corpus_dir())
    leave = next(d for d in docs if d.doc_id == 'POL-LEAVE-002')
    expense = next(d for d in docs if d.doc_id == 'POL-EXPENSE-004')
    hits = [hit(expense, 'b', '报销发票要求'), hit(leave, 'a', '病假连续两天须提供医疗机构凭据')]
    assert _topic_context('病假和报销各要什么凭据？', hits, {d.doc_id: d for d in [leave, expense]}) == hits


def test_filter_never_adds_unsummoned_blocks_or_crosses_current_doc_pool():
    docs = load_corpus(corpus_dir())
    leave = next(d for d in docs if d.doc_id == 'POL-LEAVE-002')
    noise = next(d for d in docs if d.doc_id == 'POL-SALES-007')
    hits = [hit(leave, 'a', '额度退回'), hit(noise, 'b', '取消订单')]
    kept = _topic_context('休假取消', hits, {d.doc_id: d for d in [leave, noise]})
    assert kept == hits[:1]


def test_filtered_api_answer_sources_restore_without_unrelated_documents(tmp_path, monkeypatch):
    from test_refactor_b_ask_resume import app_client
    from aiyykf.core.dependencies import get_model_gateway
    ranked_candidates(monkeypatch, apply_topic_filter=True)
    seen = []
    gateway = SimpleNamespace(is_stub=False, execution_kind='test-double', respond=lambda messages: seen.extend(messages) or
        ModelReply(content='取消已批年假须主管确认[2]，开始日前额度退回[1]。', model='offline-replay'))
    client, _ = app_client(tmp_path)
    client.app.dependency_overrides[get_model_gateway] = lambda: gateway
    auth = client.post('/api/auth/login', json={'username': 'demo', 'password': 'demo'})
    response = client.post('/api/knowledge/ask', json={'question': QUESTION, 'as_of': '2026-11-25'},
        headers={'X-CSRF-Token': auth.json()['csrf_token']})
    assert response.status_code == 200
    body = response.json()
    assert len(body['citations']) == 2
    assert all(c['doc_id'] == 'POL-LEAVE-002' for c in body['citations'])
    assert 'POL-SALES-007' not in seen[-1]['content'] and 'POL-DATA-009' not in seen[-1]['content']
    saved = client.get('/api/results/' + body['result_id'])
    assert saved.status_code == 200
    assert saved.json()['result']['citations'] == body['citations']
    assert saved.json()['result']['answer'] == body['answer']


def test_policy_reading_list_is_not_evidence_for_cancellation_rules():
    from aiyykf.knowledge.answer import _chunks_for
    docs = load_corpus(corpus_dir())
    chunks = {c.chunk_id: c for c in _chunks_for(docs)}
    by_doc = {d.doc_id: d for d in docs}
    keys = ['POL-LEAVE-002#6', 'POL-LEAVE-002#3', 'POL-COMPANY-001#3']
    hits = [hit(by_doc[chunks[k].doc_id], k, chunks[k].text) for k in keys]
    kept = _topic_context(QUESTION, hits, by_doc)
    assert [h.chunk_id for h in kept] == keys[:2]


def test_reading_or_catalog_questions_still_keep_policy_lists():
    docs = load_corpus(corpus_dir())
    leave = next(d for d in docs if d.doc_id == 'POL-LEAVE-002')
    company = next(d for d in docs if d.doc_id == 'POL-COMPANY-001')
    hits = [hit(leave, 'a', '请休假制度'), hit(company, 'b', '3. 《请休假管理办法》；')]
    for question in ['入职必读制度有哪些，含休假吗？', '休假相关制度的阅读清单是什么？', '休假制度目录怎么查？']:
        assert _topic_context(question, hits, {d.doc_id: d for d in [leave, company]}) == hits


def test_titles_inside_actual_requirements_are_not_dropped_as_catalog_items():
    docs = load_corpus(corpus_dir())
    leave = next(d for d in docs if d.doc_id == 'POL-LEAVE-002')
    company = next(d for d in docs if d.doc_id == 'POL-COMPANY-001')
    hits = [hit(leave, 'a', '主管确认'), hit(company, 'b', '3. 休假审批应依据《请休假管理办法》由代理负责人复核。')]
    assert _topic_context('休假审批要求是什么？', hits, {d.doc_id: d for d in [leave, company]}) == hits
