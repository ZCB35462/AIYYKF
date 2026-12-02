from datetime import date
import json

import pytest

from test_refactor_b_ask_resume import app_client, login


@pytest.mark.parametrize('question', ['这个月我报销了多少钱？', '我本月报销总额是多少', '我的报销金额', '本月我的工资发了多少？',
    '按照公司规定，我本月实际报销金额是多少？', '我这个月实际工资金额是多少，按什么标准发的？'])
def test_personal_amount_is_detected_without_blocking_policy_rules(question):
    from aiyykf.knowledge.answer import _is_personal
    assert _is_personal(question)


@pytest.mark.parametrize('question', ['报销限额是多少？', '我出差住宿最多能报销多少钱？', '报销需要什么材料？', '个人报销审批流程是什么？'])
def test_policy_rules_are_not_personal_records(question):
    from aiyykf.knowledge.answer import _is_personal
    assert not _is_personal(question)


@pytest.mark.parametrize('question,mode', [('这个月我报销了多少钱？', 'unsupported'), ('这个月的收款是多少？', 'wrong_workspace')])
def test_knowledge_value_request_skips_retrieval_model_and_health_and_restores_status(tmp_path, monkeypatch, question, mode):
    client, store = app_client(tmp_path)
    csrf = login(client)
    def forbidden(*args, **kwargs):
        pytest.fail('Value requests must not run policy retrieval, health or a model')
    monkeypatch.setattr('aiyykf.api.knowledge.answer_policy_question', forbidden)
    monkeypatch.setattr('aiyykf.knowledge.embeddings.get_embedding_provider', forbidden)
    response = client.post('/api/knowledge/ask', headers={'X-CSRF-Token': csrf}, json={'question': question})
    assert response.status_code == 200
    body = response.json()
    assert body['mode'] == mode and body['execution_kind'] == 'not_run'
    assert body['citations'] == body['retrieved'] == []
    assert body['next_action'] == {'workspace': 'analysis', 'question': question}
    assert body['version_context']['used_versions'] == []
    saved = client.get('/api/threads/' + body['thread_id'] + '/messages').json()['messages'][-1]['result']
    assert saved['mode'] == mode and saved['next_action'] == body['next_action']
    audit = [a for a in client.app.state.audit.entries() if a['action'] == 'knowledge.ask'][-1]
    assert audit['safe_details']['decision'] == body['refusal_reason']


@pytest.mark.parametrize('question,code', [
    ('这个月我报销了多少钱？', 'PERSONAL_AMOUNT_UNAVAILABLE'),
    ('本月支付成功金额是多少？', 'REQUESTED_PERIOD_UNAVAILABLE'),
    ('这个月的收款是多少？', 'METRIC_CLARIFICATION_REQUIRED'),
    ('这个月收款', 'METRIC_CLARIFICATION_REQUIRED'),
    ('本月净收款', 'REQUESTED_PERIOD_UNAVAILABLE'),
])
def test_analysis_preflight_is_deterministic_and_audited(tmp_path, monkeypatch, question, code):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    monkeypatch.setattr('aiyykf.analysis.request_refusal.business_today', lambda: date(2026, 12, 1), raising=False)
    def forbidden(*args, **kwargs):
        pytest.fail('Preflight refusal must not invoke the model')
    monkeypatch.setattr('aiyykf.analysis.graph.run_analysis', forbidden)
    response = client.post('/api/analysis/ask', headers={'X-CSRF-Token': csrf}, json={'question': question})
    assert response.status_code == 200
    body = response.json()
    assert body['state'] == 'needs_clarification' and body['error_code'] == code
    assert body['execution_kind'] == 'not_run'
    assert not body['answer_result_id'] and not body['facts'] and not body['query_spec']
    if code == 'REQUESTED_PERIOD_UNAVAILABLE':
        assert '2026-12-01' in body['answer'] and '2026-02' in body['answer']
    events = [a for a in client.app.state.audit.entries() if a['action'] == 'analysis.ask']
    diagnostics = events[-1]['safe_details']
    assert diagnostics['decision'] == code and diagnostics['tool_steps'] == []
    assert 'sql' not in json.dumps(diagnostics).lower()


def test_supported_and_partially_covered_periods_still_reach_model(tmp_path, monkeypatch):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    calls = []
    monkeypatch.setattr('aiyykf.analysis.graph.run_analysis', lambda *a, **k: calls.append(k['question']) or {
        'status': 'needs_clarification', 'content': '请补充条件', 'observations': [], 'facts': {}})
    for question in ['2026年2月支付金额是多少？', '2026年1月至3月净收款是多少？', '上月有哪些数据？']:
        assert client.post('/api/analysis/ask', headers={'X-CSRF-Token': csrf}, json={'question': question, 'use_real_model': False}).status_code == 200
    assert len(calls) == 3


def test_coverage_preflight_never_reveals_other_regions(tmp_path, monkeypatch):
    import sqlite3
    client, _ = app_client(tmp_path)
    csrf = login(client)
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        conn.execute("UPDATE cash_events SET occurred_at='2099-12-10T12:00:00' WHERE region_code='CN-WEST'")
    monkeypatch.setattr('aiyykf.analysis.graph.run_analysis', lambda *a, **k: pytest.fail('must refuse before model'))
    body = client.post('/api/analysis/ask', headers={'X-CSRF-Token': csrf},
        json={'question': '2099年12月支付成功金额是多少？'}).json()
    assert body['error_code'] in {
        'REQUESTED_PERIOD_UNAVAILABLE',
        'REQUESTED_PERIOD_NOT_STARTED',
    }
    assert '2099-12-10' not in body['answer']


def test_rule_followup_does_not_reuse_an_unsupported_personal_question(tmp_path, monkeypatch):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    first = client.post('/api/knowledge/ask', headers={'X-CSRF-Token': csrf},
        json={'question': '这个月我报销了多少钱？'}).json()
    seen = []
    def answer(question, *args, **kwargs):
        seen.append(question)
        return {'answer': '请查询现行标准', 'mode': 'no_answer', 'citations': [], 'retrieved': []}
    monkeypatch.setattr('aiyykf.api.knowledge.answer_policy_question', answer)
    response = client.post('/api/knowledge/ask', headers={'X-CSRF-Token': csrf},
        json={'question': '报销限额是多少？', 'thread_id': first['thread_id'], 'use_real_model': False})
    assert response.status_code == 200
    assert seen == ['报销限额是多少？']
