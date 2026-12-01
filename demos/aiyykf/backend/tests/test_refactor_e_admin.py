import base64
import hashlib
import sqlite3
import json

import pytest

from test_refactor_b_ask_resume import app_client, login
from test_refactor_e_imports import package


def admin(tmp_path):
    client, store = app_client(tmp_path)
    client.app.state.knowledge_local_only = True
    auth = client.post('/api/auth/login', json={'username': 'demo', 'password': 'demo'}).json()
    return client, store, {'X-CSRF-Token': auth['csrf_token']}


def submit(client, headers, request_id='one', payload=None):
    return client.post('/api/admin/workspace/data/import', headers=headers, json={
        'request_id': request_id, 'filename': 'cash.zip', 'content_base64': base64.b64encode(payload or package()).decode()})


def test_first_import_without_seed_has_empty_state_and_no_fake_restore(tmp_path):
    client, _, headers = admin(tmp_path)
    del client.app.state.business_db_path
    del client.app.state.dataset_id
    response = client.get('/api/admin/workspace/data')
    assert response.status_code == 200
    before = response.json()
    assert before['active'] is None and before['metrics'] == [] and not before['can_restore']
    task_id = submit(client, headers, 'first-import').json()['task_id']
    assert client.get('/api/admin/workspace/data').json()['active'] is None
    response = client.post(f'/api/admin/workspace/data/{task_id}/activate', headers=headers,
        json={'expected_revision': before['revision']})
    assert response.status_code == 200
    after = client.get('/api/admin/workspace/data').json()
    assert after['active']['rows'] == 2 and not after['can_restore']
    restored = client.post('/api/admin/workspace/data/restore', headers=headers,
        json={'expected_revision': after['revision']})
    assert restored.status_code == 409
    assert '没有可恢复' in restored.json()['error']['message']


def test_task_store_idempotency_cancel_restart_and_content_conflict(tmp_path):
    from aiyykf.core.maintenance import MaintenanceStore, MaintenanceError
    store = MaintenanceStore(tmp_path / 'state.sqlite')
    task, created = store.create('data', 'user', 'r1', {'fingerprint': 'a'})
    assert created
    assert store.create('data', 'user', 'r1', {'fingerprint': 'a'})[0]['task_id'] == task['task_id']
    with pytest.raises(MaintenanceError):
        store.create('data', 'user', 'r1', {'fingerprint': 'b'})
    store.cancel(task['task_id'])
    assert not store.finish(task['task_id'], 'ready', {'ok': True})
    assert store.get(task['task_id'])['state'] == 'cancelled'
    running, _ = store.create('data', 'user', 'r2', {})
    store.recover()
    assert MaintenanceStore(tmp_path / 'state.sqlite').get(running['task_id'])['state'] == 'interrupted'


def test_import_preview_never_changes_active_until_confirm_and_restores(tmp_path):
    client, store, headers = admin(tmp_path)
    original = client.app.state.business_db_path
    digest = hashlib.sha256(original.read_bytes()).hexdigest()
    first = submit(client, headers)
    assert first.status_code == 200
    task_id = first.json()['task_id']
    overview = client.get('/api/admin/workspace/data').json()
    task = next(t for t in overview['tasks'] if t['task_id'] == task_id)
    assert task['state'] == 'ready'
    assert task['report']['cash']['net_cent'] == 8800
    assert client.app.state.business_db_path == original
    activated = client.post(f'/api/admin/workspace/data/{task_id}/activate', headers=headers, json={'expected_revision': overview['revision']})
    assert activated.status_code == 200
    assert client.app.state.business_db_path != original
    restored = client.post('/api/admin/workspace/data/restore', headers=headers, json={'expected_revision': activated.json()['revision']})
    assert restored.status_code == 200
    assert client.app.state.business_db_path == original
    assert hashlib.sha256(original.read_bytes()).hexdigest() == digest
    assert submit(client, headers).json()['task_id'] == task_id


def test_bad_import_persists_error_and_stale_switch_and_modified_candidate_block(tmp_path):
    client, _, headers = admin(tmp_path)
    bad = submit(client, headers, 'bad', package(**{'cash_events.csv': 'wrong\n'})).json()
    tasks = client.get('/api/admin/workspace/data').json()['tasks']
    assert next(t for t in tasks if t['task_id'] == bad['task_id'])['state'] == 'failed'
    good = submit(client, headers).json()
    task = client.app.state.maintenance_store.get(good['task_id'])
    with sqlite3.connect(task['payload']['candidate_path']) as conn:
        conn.execute('UPDATE cash_events SET amount_cent=0')
    response = client.post(f"/api/admin/workspace/data/{good['task_id']}/activate", headers=headers, json={'expected_revision': 0})
    assert response.status_code == 409


def test_admin_mutations_require_capability_and_csrf(tmp_path):
    client, _, headers = admin(tmp_path)
    assert submit(client, {}).status_code == 403
    login(client)
    assert client.get('/api/admin/workspace/data').status_code == 403
    assert client.get('/api/admin/workspace/accounts').status_code == 403


def test_account_template_no_implicit_scope_and_update_revokes_sessions(tmp_path):
    client, store, headers = admin(tmp_path)
    response = client.post('/api/admin/workspace/accounts', headers=headers, json={'user_id': 'newuser', 'password': 'initial-pass', 'role': 'business', 'data_scopes': ['CN-EAST'], 'doc_scopes': ['employee']})
    assert response.status_code == 200
    second = type(client)(client.app)
    assert second.post('/api/auth/login', json={'username': 'newuser', 'password': 'initial-pass'}).status_code == 200
    who = second.get('/api/me').json()
    assert who['data_scopes'] == ['CN-EAST'] and who['doc_scopes'] == ['employee']
    assert 'publish_config' not in who['capabilities']
    changed = client.patch('/api/admin/workspace/accounts/newuser', headers=headers, json={'role': 'business', 'data_scopes': [], 'doc_scopes': [], 'enabled': False, 'expected_revision': 1})
    assert changed.status_code == 200
    assert second.get('/api/me').status_code == 401
    assert second.post('/api/auth/login', json={'username': 'newuser', 'password': 'initial-pass'}).status_code == 401
    assert client.patch('/api/admin/workspace/accounts/demo', headers=headers, json={'role': 'business', 'data_scopes': [], 'doc_scopes': [], 'enabled': False, 'expected_revision': 1}).status_code == 409


def test_feedback_business_resolution_is_persistent_and_revision_checked(tmp_path):
    client, _, headers = admin(tmp_path)
    service = client.app.state.feedback_service
    identity = client.app.state.account_store._load_identity('demo')
    fb = service.submit_feedback(identity, 'result', 'knowledge', '制度有误')
    updated = client.patch(f'/api/admin/workspace/feedback/{fb.feedback_id}', headers=headers, json={'state': 'in_progress', 'note': '正在核对', 'expected_revision': 1})
    assert updated.status_code == 200
    assert updated.json()['assignee'] == 'demo'
    assert client.patch(f'/api/admin/workspace/feedback/{fb.feedback_id}', headers=headers, json={'state': 'resolved', 'note': '已更新', 'expected_revision': 1}).status_code == 409
    done = client.patch(f'/api/admin/workspace/feedback/{fb.feedback_id}', headers=headers, json={'state': 'resolved', 'note': '已核对原文', 'expected_revision': 2})
    assert done.status_code == 200
    assert done.json()['business_state'] == 'resolved'
    assert done.json()['status'] == 'submitted'
    assert len(done.json()['handling_events']) == 2


def test_document_draft_and_one_action_publish_then_authorized_fulltext(tmp_path):
    client, _, headers = admin(tmp_path)
    payload = {'request_id': 'doc1', 'title': '验收申请办法', 'category': 'company', 'effective_start': '2026-01-01', 'effective_end': '',
        'read_scopes': ['employee'], 'source': '# 申请\n提交申请时需提供原始凭证。', 'doc_id': '', 'version': ''}
    draft = client.post('/api/admin/workspace/documents', headers=headers, json=payload)
    assert draft.status_code == 200
    task_id = draft.json()['task_id']
    result = client.post(f'/api/admin/workspace/documents/{task_id}/publish', headers=headers, json={})
    assert result.status_code == 200
    tasks = client.get('/api/admin/workspace/documents').json()['tasks']
    task = next(t for t in tasks if t['task_id'] == task_id)
    assert task['state'] == 'published'
    assert task['report']['local_searchable']
    library = client.get('/api/knowledge/library?as_of=2026-11-23').json()
    assert any(d['title'] == '验收申请办法' for d in library['documents'])


def test_content_editor_cannot_expand_document_scope_or_manage_accounts(tmp_path):
    client, _, _ = admin(tmp_path)
    auth = client.post('/api/auth/login', json={'username': 'ops_east', 'password': 'demo-ops-east'}).json()
    response = client.post('/api/admin/workspace/documents', headers={'X-CSRF-Token': auth['csrf_token']}, json={'request_id': 'x', 'title': 'x', 'category': 'company', 'effective_start': '2026-01-01', 'effective_end': '', 'read_scopes': ['security'], 'source': 'secret', 'doc_id': '', 'version': ''})
    assert response.status_code == 403


def test_future_replacement_preserves_prior_date_and_baseline_can_be_retired(tmp_path):
    client, _, headers = admin(tmp_path)
    overview = client.get('/api/admin/workspace/documents').json()
    doc = next(d for d in overview['documents'] if d['category'] == 'company')
    payload = {'request_id': 'future', 'doc_id': doc['doc_id'], 'version': '99.0', 'title': doc['title'], 'category': 'company', 'effective_start': '2027-01-01', 'effective_end': '', 'read_scopes': doc['read_scopes'], 'source': '# 新规\n新版只适用于2027年。'}
    draft = client.post('/api/admin/workspace/documents', headers=headers, json=payload).json()
    client.post(f"/api/admin/workspace/documents/{draft['task_id']}/publish", headers=headers, json={})
    today = client.get('/api/knowledge/library?as_of=2026-11-23').json()['documents']
    future = client.get('/api/knowledge/library?as_of=2027-02-01').json()['documents']
    assert any(d['version_id'] == doc['version_id'] for d in today)
    assert any(d['version_id'] == doc['doc_id']+'@99.0' for d in future)
    revision = client.get('/api/admin/workspace/documents').json()['revision']
    response = client.post(f"/api/admin/workspace/documents/{doc['doc_id']}/99.0/retire", headers=headers, json={'expected_revision': revision})
    assert response.status_code == 200
    future = client.get('/api/knowledge/library?as_of=2027-02-01').json()['documents']
    assert not any(d['version_id'] == doc['doc_id']+'@99.0' for d in future)


def test_baseline_retirement_and_publication_failure_do_not_resurrect_or_replace(tmp_path, monkeypatch):
    client, _, headers = admin(tmp_path)
    overview = client.get('/api/admin/workspace/documents').json()
    doc = overview['documents'][0]
    response = client.post(f"/api/admin/workspace/documents/{doc['doc_id']}/{doc['version']}/retire", headers=headers, json={'expected_revision': overview['revision']})
    assert response.status_code == 200
    assert client.get(f"/api/knowledge/library/{doc['version_id']}").status_code == 404
    pub = client.app.state.publication_store
    before = {p.name:p.read_bytes() for p in pub.active_dir.glob('*.md')}
    def fail(*a, **k):
        raise RuntimeError('simulated index or snapshot failure')
    monkeypatch.setattr(pub, 'publish_candidate', fail)
    draft = client.post('/api/admin/workspace/documents', headers=headers, json={'request_id':'failure','title':'失败候选','category':'company','effective_start':'2026-01-01','read_scopes':['employee'],'source':'# 正文\n新内容。'}).json()
    client.post(f"/api/admin/workspace/documents/{draft['task_id']}/publish", headers=headers, json={})
    tasks = client.get('/api/admin/workspace/documents').json()['tasks']
    assert next(t for t in tasks if t['task_id']==draft['task_id'])['state']=='failed'
    assert {p.name:p.read_bytes() for p in pub.active_dir.glob('*.md')} == before


def test_seed_restart_preserves_managed_account_and_data_request_replay(tmp_path):
    client, store, headers = admin(tmp_path)
    grant = client.get('/api/me').json()['grant_revision']
    # Mutating another seeded account must not be overwritten at the next seed.
    changed = client.patch('/api/admin/workspace/accounts/ops_east', headers=headers, json={'role':'business','data_scopes':[],'doc_scopes':[],'enabled':False,'expected_revision':1})
    assert changed.status_code == 200
    store.seed_demo_accounts()
    assert store._load_identity('ops_east') is None
    first = submit(client, headers)
    overview = client.get('/api/admin/workspace/data').json()
    assert client.post(f"/api/admin/workspace/data/{first.json()['task_id']}/activate",headers=headers,json={'expected_revision':overview['revision']}).status_code==200
    assert submit(client, headers).json()['task_id'] == first.json()['task_id']


def test_registry_write_failure_restores_snapshot_after_directory_switch(tmp_path, monkeypatch):
    client, _, headers = admin(tmp_path)
    draft = client.post('/api/admin/workspace/documents', headers=headers, json={'request_id':'first','title':'原版本','category':'company','effective_start':'2026-01-01','read_scopes':['employee'],'source':'# 原文\n原内容。'}).json()
    client.post(f"/api/admin/workspace/documents/{draft['task_id']}/publish", headers=headers, json={})
    pub=client.app.state.publication_store
    before={p.name:p.read_bytes() for p in pub.active_dir.iterdir()}
    conn=pub._conn
    class Failure:
        def __getattr__(self,name):return getattr(conn,name)
        def execute(self,sql,*args):
            if 'INSERT OR REPLACE INTO doc_active' in sql:raise sqlite3.OperationalError('injected registry failure')
            return conn.execute(sql,*args)
    monkeypatch.setattr(pub,'_conn',Failure())
    second=client.post('/api/admin/workspace/documents',headers=headers,json={'request_id':'second','title':'失败版本','category':'company','effective_start':'2026-01-01','read_scopes':['employee'],'source':'# 新原文\n不应启用。'}).json()
    client.post(f"/api/admin/workspace/documents/{second['task_id']}/publish",headers=headers,json={})
    assert {p.name:p.read_bytes() for p in pub.active_dir.iterdir()}==before


def test_vector_candidate_collection_is_separate_and_failure_keeps_current(tmp_path):
    from aiyykf.knowledge.publication_index import snapshot_marker
    client, _, headers=admin(tmp_path)
    client.app.state.knowledge_local_only=False
    stores=[]
    class Vector:
        def __init__(self,name):self.collection=name;self.points=[];stores.append(self)
        def available(self):return True
        def ensure_collection(self,**kwargs):pass
        def replace_all(self,points):self.points=list(points)
        def count(self):return len(self.points)
    client.app.state.publication_vector_factory=Vector
    def publish(rid):
        draft=client.post('/api/admin/workspace/documents',headers=headers,json={'request_id':rid,'title':rid,'category':'company','effective_start':'2026-01-01','read_scopes':['employee'],'source':'# 说明\n原始凭证需保管。'}).json()
        client.post(f"/api/admin/workspace/documents/{draft['task_id']}/publish",headers=headers,json={})
    publish('vec1')
    marker=snapshot_marker(client.app)
    original_points=list(stores[0].points)
    publish('vec2')
    assert snapshot_marker(client.app)['collection']!=marker['collection']
    assert stores[0].points==original_points
    assert len(stores)==2


@pytest.mark.parametrize('committed',[False,True])
def test_restart_recovers_the_matching_corpus_and_registry_after_interrupted_switch(tmp_path,committed):
    from aiyykf.knowledge.publication import PublicationStore
    active=tmp_path/'active-corpus'
    pub=PublicationStore(tmp_path/'publication.sqlite',active_dir=active)
    active.mkdir();(active/'policy.md').write_text('old',encoding='utf-8')
    trash=tmp_path/'active-corpus.old-recovery'
    active.rename(trash);active.mkdir();(active/'policy.md').write_text('new',encoding='utf-8')
    (tmp_path/'active-corpus.switch.json').write_text(json.dumps({'revision':0,'trash':trash.name,'temporary':'active-corpus.tmp-recovery','had_active':True}),encoding='utf-8')
    if committed:
        pub._conn.execute("UPDATE pub_meta SET value='1' WHERE key='revision'");pub._conn.commit()
    pub.close()
    restored=PublicationStore(tmp_path/'publication.sqlite',active_dir=active)
    assert (active/'policy.md').read_text(encoding='utf-8')==('new' if committed else 'old')
    assert not trash.exists()
    restored.close()


def test_feedback_evidence_rechecks_current_business_scope(tmp_path):
    client,store,headers=admin(tmp_path)
    query=client.post('/api/analysis/query',headers=headers,json={'metric_ids':['M01'],'period':{'start':'2026-02-01','end':'2026-03-01'},'group_by':[]})
    assert query.status_code==200
    result_id=query.json()['result_id']
    feedback=client.post('/api/feedback',headers=headers,json={'result_id':result_id,'target':'analysis','comment':'核对本轮金额'}).json()
    feedback_id=feedback['feedback_id']
    response=client.get(f'/api/admin/workspace/feedback/{feedback_id}/evidence')
    assert response.status_code==200
    assert response.json()['result']['result_id']==result_id
    conn=store._require_conn();conn.execute("UPDATE accounts SET data_scopes='' WHERE user_id='demo'");conn.commit()
    denied=client.get(f'/api/admin/workspace/feedback/{feedback_id}/evidence')
    assert denied.status_code==403
    assert 'totals' not in denied.text


def test_account_migration_has_a_restart_safe_pre_e_backup(tmp_path):
    client,store,headers=admin(tmp_path)
    backup=store._db_path.with_name(store._db_path.name+'.pre-e.sqlite')
    assert backup.exists()
    with sqlite3.connect(backup) as conn:
        assert conn.execute('PRAGMA quick_check').fetchone()[0]=='ok'
        assert conn.execute("SELECT count(*) FROM accounts").fetchone()[0]==6
        assert 'enabled' not in {r[1] for r in conn.execute('PRAGMA table_info(accounts)')}
    from aiyykf.core.account_admin import initialize_accounts
    before=hashlib.sha256(backup.read_bytes()).hexdigest()
    initialize_accounts(store)
    assert hashlib.sha256(backup.read_bytes()).hexdigest()==before


def test_scoped_publisher_cannot_replace_a_more_sensitive_document_through_legacy_service(tmp_path):
    from aiyykf.knowledge.publication import PublicationStore
    from aiyykf.knowledge.corpus import load_corpus
    from aiyykf.core.assets import corpus_dir
    from aiyykf.core.identity import Identity,AccessDenied
    pub=PublicationStore(tmp_path/'pub.sqlite',active_dir=tmp_path/'active-corpus')
    original=next(d for d in load_corpus(corpus_dir()) if set(d.read_scopes)-{'employee'})
    restricted=Identity(user_id='editor',capabilities=frozenset({'edit_documents','publish_documents'}),doc_scopes=frozenset({'employee'}))
    meta={'doc_id':original.doc_id,'version':'99.0','title':original.title,'category':original.category,'status':'active',
        'effective_range':'2027-01-01/9999-12-31','applicability_event':'*','read_scopes':['employee']}
    candidate=pub.create_document_candidate('# 新版\n内容。',meta,identity=restricted)
    assert pub.validate_candidate(candidate)['ok']
    with pytest.raises(AccessDenied):
        pub.publish_candidate(candidate,identity=restricted,expected_revision=0,base_dir=corpus_dir(),preserve_versions=True)
