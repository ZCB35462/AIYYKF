import json
from pathlib import Path

from test_refactor_b_ask_resume import app_client,login
from aiyykf.agents.model_gateway import ModelGateway,ModelReply


def test_answer_anchor_follows_requested_metric_and_period_not_last_supporting_query(tmp_path,monkeypatch):
    client,_=app_client(tmp_path);csrf=login(client)
    def tool(mids,month):
        return ModelReply(model='offline-replay',tool_calls=[{'id':'call-'+str(month)+str(mids),'type':'function','function':{
            'name':'query_metrics','arguments':json.dumps({'metric_ids':mids,'period':{'start':f'2026-{month:02d}-01','end':'2026-02-01' if month==1 else '2026-03-01'}})}}])
    queue=[tool(['M01','M03'],1),tool(['M01','M02','M03'],2),tool(['M02'],1),ModelReply(content='1月净收款详见查询结果。',model='offline-replay')]
    monkeypatch.setattr(ModelGateway,'respond',lambda *a,**k:queue.pop(0))
    response=client.post('/api/analysis/ask',headers={'X-CSRF-Token':csrf},json={'question':'2026年1月净收款是多少？'})
    assert response.status_code==200
    body=response.json()
    assert body['facts']['totals']['M03']>0
    assert body['query_spec']['metric_ids']==['M01','M03']
    assert body['query_spec']['period']['start']=='2026-01-01'
    assert body['work_package']['run_id']==body['answer_result_id']==body['facts']['result_id']
    assert body['history_saved']
    restored=client.get('/api/results/'+body['answer_result_id']).json()
    assert 'M03' in json.dumps(restored)
    conn=client.app.state.account_store._require_conn()
    conn.execute("UPDATE accounts SET capabilities=capabilities||',export_analysis' WHERE user_id='ops_east'");conn.commit()
    download=client.post('/api/analysis/export',headers={'X-CSRF-Token':csrf},json={'result_id':body['answer_result_id']})
    assert download.status_code==200
    assert '期间净收款' in download.content.decode('utf-8-sig')


def test_followup_metric_uses_latest_user_question_not_assistant_number_guess():
    from aiyykf.analysis.answer_anchor import requested_metric_ids
    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.core.assets import catalog_path
    catalog=load_catalog(catalog_path())
    history=[{'role':'user','content':'2026年2月净收款是多少？'},{'role':'assistant','content':'退款很多，利润不存在。'}]
    assert requested_metric_ids('换成1月呢？',history,catalog)=={'M03'}
    assert requested_metric_ids('同月退款呢？',history,catalog)=={'M02'}


def test_restored_followup_binds_net_metric_in_same_thread(tmp_path,monkeypatch):
    client,_=app_client(tmp_path);csrf=login(client)
    def call(mids,month):
        return ModelReply(model='replay',tool_calls=[{'id':'query','type':'function','function':{'name':'query_metrics','arguments':json.dumps({
            'metric_ids':mids,'period':{'start':f'2026-{month:02d}-01','end':'2026-02-01' if month==1 else '2026-03-01'}})}}])
    queue=[call(['M03'],2),ModelReply(content='净收款详见结果',model='replay'),call(['M01','M03'],1),call(['M02'],1),ModelReply(content='净收款详见结果',model='replay')]
    monkeypatch.setattr(ModelGateway,'respond',lambda *a,**k:queue.pop(0))
    first=client.post('/api/analysis/ask',headers={'X-CSRF-Token':csrf},json={'question':'2026年2月净收款是多少？'}).json()
    thread=first['thread_id']
    assert client.get('/api/threads/'+thread+'/messages').status_code==200
    second=client.post('/api/analysis/ask',headers={'X-CSRF-Token':csrf},json={'question':'换成1月呢？','thread_id':thread}).json()
    assert second['thread_id']==thread
    assert second['query_spec']['period']['start']=='2026-01-01'
    assert 'M03' in second['facts']['totals']
    assert second['answer_result_id']==second['facts']['result_id']==second['work_package']['run_id']


def test_anchor_selection_does_not_pick_right_metric_from_wrong_period():
    from aiyykf.analysis.answer_anchor import select_answer_anchor
    from aiyykf.analysis.catalog import load_catalog
    from aiyykf.core.assets import catalog_path
    from types import SimpleNamespace
    catalog=load_catalog(catalog_path());jan=SimpleNamespace(result_id='jan');feb=SimpleNamespace(result_id='feb');refund=SimpleNamespace(result_id='refund')
    observations=[]
    for rid,mid,start,end in [('jan','M03','2026-01-01','2026-02-01'),('feb','M03','2026-02-01','2026-03-01'),('refund','M02','2026-01-01','2026-02-01')]:
        observations.append({'tool':'query_metrics','status':'ok','summary':json.dumps({'result_id':rid,'spec':{'metric_ids':[mid],'period':{'start':start,'end':end}}})})
    result=select_answer_anchor({'observations':observations},{'jan':jan,'feb':feb,'refund':refund},['jan','feb','refund'],'2026年1月净收款是多少？',[],catalog)
    assert result is jan


def test_missing_requested_metric_never_returns_supporting_refund_as_net(tmp_path,monkeypatch):
    client,_=app_client(tmp_path);csrf=login(client)
    queue=[ModelReply(model='replay',tool_calls=[{'id':'refund','type':'function','function':{'name':'query_metrics',
        'arguments':json.dumps({'metric_ids':['M02'],'period':{'start':'2026-01-01','end':'2026-02-01'}})}}]),
        ModelReply(content='详见查询结果。',model='replay')]
    monkeypatch.setattr(ModelGateway,'respond',lambda *a,**k:queue.pop(0))
    body=client.post('/api/analysis/ask',headers={'X-CSRF-Token':csrf},json={'question':'2026年1月净收款是多少？'}).json()
    assert body['state']=='ungrounded'
    assert body['error_code']=='ANSWER_RESULT_MISMATCH'
    assert not body['answer_result_id'] and not body['query_spec']
    assert not body['facts']
    assert not body['work_package']['facts'] and body['work_package']['chart'] is None
    assert '15000' not in body['answer']
    assert body['history_saved']
    assert client.get('/api/threads/'+body['thread_id']+'/messages').status_code==200
    conn=client.app.state.account_store._require_conn()
    assert conn.execute('SELECT count(*) FROM query_results').fetchone()[0]==0
    assert not client.get('/api/analysis/favorites').json()['favorites']


def test_no_match_has_no_success_candidate_example(tmp_path,monkeypatch):
    client,_=app_client(tmp_path);csrf=login(client)
    added=[]
    monkeypatch.setattr(client.app.state.fewshot_store,'add',lambda *a,**k:added.append((a,k)))
    queue=[ModelReply(model='replay',tool_calls=[{'id':'refund','type':'function','function':{'name':'query_metrics',
        'arguments':json.dumps({'metric_ids':['M02'],'period':{'start':'2026-01-01','end':'2026-02-01'}})}}]),
        ModelReply(content='详见查询结果。',model='replay')]
    monkeypatch.setattr(ModelGateway,'respond',lambda *a,**k:queue.pop(0))
    response=client.post('/api/analysis/ask',headers={'X-CSRF-Token':csrf},json={'question':'2026年1月净收款是多少？'})
    assert response.json()['error_code']=='ANSWER_RESULT_MISMATCH'
    assert added==[]


def test_missing_requested_period_never_returns_other_month(tmp_path,monkeypatch):
    client,_=app_client(tmp_path);csrf=login(client)
    queue=[ModelReply(model='replay',tool_calls=[{'id':'feb','type':'function','function':{'name':'query_metrics',
        'arguments':json.dumps({'metric_ids':['M03'],'period':{'start':'2026-02-01','end':'2026-03-01'}})}}]),
        ModelReply(content='详见查询结果。',model='replay')]
    monkeypatch.setattr(ModelGateway,'respond',lambda *a,**k:queue.pop(0))
    body=client.post('/api/analysis/ask',headers={'X-CSRF-Token':csrf},json={'question':'2026年1月净收款是多少？'}).json()
    assert body['error_code']=='ANSWER_RESULT_MISMATCH'
    assert not body['facts'] and not body['answer_result_id']
