from test_refactor_b_ask_resume import app_client,login
from test_refactor_b_conversation_api import save_knowledge


def test_b01_revocation_hides_library_source_and_saved_history(tmp_path):
    client,store=app_client(tmp_path)
    login(client)
    thread,key=save_knowledge(client,store)
    assert client.get('/api/results/knowledge-result').status_code==200
    conn=store._require_conn()
    conn.execute("UPDATE accounts SET doc_scopes='',grant_revision=grant_revision+1 WHERE user_id='ops_east'")
    conn.commit()
    assert client.get('/api/me').status_code==401
    login(client)
    responses=[client.get('/api/knowledge/library'),client.get('/api/knowledge/library/'+key),
        client.get('/api/results/knowledge-result'),client.get('/api/threads/'+thread+'/messages')]
    assert [r.status_code for r in responses]==[403,404,409,409]
    assert all('private answer' not in r.text and 'private question' not in r.text for r in responses)
    assert 'documents' not in responses[0].json()
    assert 'title' not in responses[1].text


def test_b02_other_users_history_and_export_are_rejected_even_with_export_capability(tmp_path):
    client,store=app_client(tmp_path)
    csrf=login(client)
    response=client.post('/api/analysis/query',headers={'X-CSRF-Token':csrf},json={
        'metric_ids':['M01'],'period':{'start':'2026-02-01','end':'2026-03-01'},'group_by':[]})
    assert response.status_code==200
    first=response.json()
    conn=store._require_conn()
    conn.execute("UPDATE accounts SET capabilities=capabilities||',export_analysis' WHERE user_id='ops_west'")
    conn.commit()
    csrf=login(client,'ops_west')
    responses=[client.get('/api/results/'+first['result_id']),client.get('/api/threads/'+first['thread_id']+'/messages'),
        client.post('/api/analysis/export',headers={'X-CSRF-Token':csrf},json={'result_id':first['result_id']})]
    assert [r.status_code for r in responses]==[404,404,404]
    assert all('totals' not in r.text for r in responses)
