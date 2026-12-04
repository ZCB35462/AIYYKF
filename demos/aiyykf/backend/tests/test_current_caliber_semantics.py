import json

import pytest

from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.citation import build_caliber_citations
from aiyykf.analysis.graph import build_system_prompt
from aiyykf.core.assets import catalog_path
from aiyykf.core.contracts import CaliberCitation


@pytest.mark.parametrize('month', ['01', '02'])
def test_historical_and_current_periods_carry_explicit_computation_basis(month):
    citation = build_caliber_citations(load_catalog(catalog_path()), ['M03'],
        period={'start': f'2026-{month}-01', 'end': '2026-03-01'})[0].model_dump()
    assert citation['semver'] == '2.0.0'
    assert citation['valid_from'] == '2026-02-01'
    assert citation['calculation_basis'] == 'current_uniform'
    assert citation['effective_dates_role'] == 'governance_record'


def test_old_saved_citation_does_not_acquire_unverified_computation_basis():
    old = CaliberCitation.model_validate({'metric_id': 'M03', 'semver': '1.0.0'})
    assert old.model_dump()['calculation_basis'] == 'unspecified'


def test_summary_keeps_basis_whenever_it_keeps_governance_dates():
    from aiyykf.agents.summary import compact_summary
    card = build_caliber_citations(load_catalog(catalog_path()), ['M03'])[0].model_dump()
    card['includes'] = ['long source text' * 300]
    payload = {'totals': {'M03': 10000000}, 'caliber': [card]}
    compact = json.loads(compact_summary(payload, max_chars=1600))
    assert compact['caliber'][0]['valid_from'] == '2026-02-01'
    assert compact['caliber'][0]['calculation_basis'] == 'current_uniform'
    assert compact['caliber'][0]['effective_dates_role'] == 'governance_record'


@pytest.mark.parametrize('deduction', [True, False])
def test_prompt_distinguishes_governance_from_calculation_without_asserting_comparability(deduction):
    prompt = build_system_prompt(deduction)
    assert 'calculation_basis=current_uniform' in prompt
    assert 'valid_from/valid_to' in prompt and '治理记录' in prompt
    assert '不能仅凭治理生效日推断使用了旧公式或跨期不可比' in prompt
    assert '仍需核对实际版本、范围、单位和limitations' in prompt


def test_real_queries_deliver_basis_to_model_and_store_it_across_followup(tmp_path, monkeypatch):
    from test_refactor_b_ask_resume import app_client
    from aiyykf.agents.model_gateway import ModelGateway, ModelReply
    client, _ = app_client(tmp_path)
    auth = client.post('/api/auth/login', json={'username': 'demo', 'password': 'demo'})
    assert auth.status_code == 200
    csrf = auth.json()['csrf_token']
    observed = []
    queue = []
    for month in ['02', '01']:
        queue.extend([ModelReply(model='offline-replay', tool_calls=[{'id': 'query-' + month, 'type': 'function',
            'function': {'name': 'query_metrics', 'arguments': json.dumps({'metric_ids': ['M03'],
                'period': {'start': f'2026-{month}-01', 'end': '2026-03-01' if month == '02' else '2026-02-01'}})}}]),
            ModelReply(content='按当前统一口径查询；数据水位未知。', model='offline-replay')])

    def replay(self, messages, *args, **kwargs):
        observed.extend(json.loads(m['content']) for m in messages if m.get('role') == 'tool' and m.get('name') == 'query_metrics')
        return queue.pop(0)

    monkeypatch.setattr(ModelGateway, 'respond', replay)
    headers = {'X-CSRF-Token': csrf}
    first = client.post('/api/analysis/ask', headers=headers, json={'question': '2026年2月净收款是多少？'}).json()
    assert first['state'] == 'completed'
    second = client.post('/api/analysis/ask', headers=headers, json={'question': '换成1月呢？', 'thread_id': first['thread_id']}).json()
    assert second['state'] == 'completed'
    assert second['prompt']['version'] == '2.0.1'
    assert len(observed) >= 2
    assert all(m['caliber'][0]['calculation_basis'] == 'current_uniform' for m in observed)
    assert all(m['caliber'][0]['effective_dates_role'] == 'governance_record' for m in observed)
    assert second['facts']['caliber'][0]['calculation_basis'] == 'current_uniform'
    assert second['facts']['result_id'] == second['answer_result_id']
    stored = client.get('/api/results/' + second['answer_result_id']).json()['result']
    assert stored['facts']['caliber'][0]['effective_dates_role'] == 'governance_record'
    assert stored['facts']['totals'] == second['facts']['totals']
    assert first['facts']['totals']['M03'] == 8000000
    assert second['facts']['totals']['M03'] == 10000000
