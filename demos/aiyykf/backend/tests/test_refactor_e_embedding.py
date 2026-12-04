import json

from test_refactor_e_admin import admin


def test_embedding_candidate_switches_connection_and_index_atomically_and_masks_keys(tmp_path):
    client,store,headers=admin(tmp_path)
    runtime=client.app.state.runtime_config
    before=runtime.snapshot()
    payload={'request_id':'embed1','provider':'hash','base_url':'','model':'','api_key':'private-candidate-key','expected_revision':0}
    response=client.post('/api/admin/workspace/embedding',headers=headers,json=payload)
    assert response.status_code==200
    task_id=response.json()['task_id']
    view=client.get('/api/admin/workspace/embedding').json()
    assert view['revision']==1
    assert view['provider']=='hash'
    assert 'private-candidate-key' not in json.dumps(view)
    task=client.app.state.maintenance_store.get(task_id)
    assert task['state']=='published'
    assert runtime.get('embedding.provider')=='hash'
    from aiyykf.knowledge.publication_index import snapshot_marker
    assert snapshot_marker(client.app)['mode']=='local'
    repeated=client.post('/api/admin/workspace/embedding',headers=headers,json=payload)
    assert repeated.json()['task_id']==task_id


def test_failed_embedding_build_keeps_old_connection_and_index(tmp_path,monkeypatch):
    client,store,headers=admin(tmp_path)
    runtime=client.app.state.runtime_config
    before=runtime.snapshot()
    def broken(*args,**kwargs):
        def build(snapshot):raise RuntimeError('cannot build embedding candidate')
        return build
    monkeypatch.setattr('aiyykf.knowledge.publication_index.snapshot_index_builder',broken)
    response=client.post('/api/admin/workspace/embedding',headers=headers,json={'request_id':'embed2','provider':'hash','base_url':'','model':'','api_key':'secret-key','expected_revision':0})
    assert response.status_code==200
    task=client.app.state.maintenance_store.get(response.json()['task_id'])
    assert task['state']=='failed'
    assert runtime.snapshot()==before


def test_stale_embedding_revision_and_no_csrf_are_rejected(tmp_path):
    client,_,headers=admin(tmp_path)
    payload={'request_id':'stale','provider':'hash','base_url':'','model':'','expected_revision':3}
    assert client.post('/api/admin/workspace/embedding',headers=headers,json=payload).status_code==409
    assert client.post('/api/admin/workspace/embedding',json=payload).status_code==403
