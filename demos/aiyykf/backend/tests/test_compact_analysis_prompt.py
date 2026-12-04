import pytest

from aiyykf.analysis.graph import build_system_prompt,PERIOD_RULE


@pytest.mark.parametrize('deduction',[False,True])
def test_prompt_has_no_forced_sections_or_fictional_chart_claims(deduction):
    prompt=build_system_prompt(deduction)
    assert '固定输出结构' not in prompt
    assert '【可视化】' not in prompt
    assert '【推荐追问】' not in prompt
    assert '不要声称已显示或生成图表' in prompt
    assert '先用一至三句直接回答' in prompt
    assert PERIOD_RULE in prompt
    assert 'query_metrics' in prompt and 'list_metrics' in prompt
    assert '整数分' in prompt and 'caliber' in prompt
    assert '归因红线' in prompt and '决策边界红线' in prompt


def test_off_mode_contains_no_risk_generation_instructions():
    prompt=build_system_prompt(False)
    assert '禁止推演' in prompt
    assert '可能原因' not in prompt


def test_prompt_only_requests_data_needed_for_current_question():
    prompt=build_system_prompt(False)
    assert '不为凑段落追加对比、归因或替代指标查询' in prompt
    assert '无权或缺少事实' in prompt


def test_business_api_passes_compact_prompt_and_keeps_real_kpi(tmp_path,monkeypatch):
    import json
    from test_refactor_b_ask_resume import app_client,login
    from aiyykf.agents.model_gateway import ModelGateway,ModelReply
    client,_=app_client(tmp_path);csrf=login(client);seen=[]
    queue=[ModelReply(model='offline-replay',tool_calls=[{'id':'query','type':'function','function':{'name':'query_metrics',
        'arguments':json.dumps({'metric_ids':['M03'],'period':{'start':'2026-02-01','end':'2026-03-01'}})}}]),
        ModelReply(content='2月净收款按本轮查询结果返回；更新时间未知。',model='offline-replay')]
    def replay(self,messages,*args,**kwargs):
        seen.append(messages[0]['content'])
        return queue.pop(0)
    monkeypatch.setattr(ModelGateway,'respond',replay)
    body=client.post('/api/analysis/ask',headers={'X-CSRF-Token':csrf},json={'question':'2026年2月净收款是多少？'}).json()
    assert all('不要声称已显示或生成图表' in p and '固定输出结构' not in p for p in seen)
    assert body['state']=='completed'
    assert body['facts']['totals']['M03']>0
    assert body['prompt']['version']=='2.0.1'
    assert body['answer_result_id']==body['facts']['result_id']
    assert body['history_saved']
