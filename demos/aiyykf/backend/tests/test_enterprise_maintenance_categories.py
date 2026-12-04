from pathlib import Path
from types import SimpleNamespace

from test_refactor_e_admin import admin
from aiyykf.knowledge.corpus import load_corpus, allowed_documents

ENTERPRISE = Path(__file__).resolve().parents[2] / 'assets/enterprise-demo/docs'


def enterprise_admin(tmp_path):
    client, store, headers = admin(tmp_path)
    client.app.state.corpus_dir = ENTERPRISE
    return client, store, headers


def payload(category, request_id='enterprise-category'):
    return {'request_id': request_id, 'title': '企业分类验收资料', 'category': category,
        'effective_start': '2026-11-30', 'read_scopes': ['employee'],
        'source': '# 保管\n原始凭证应由经办人保管。'}


def test_categories_follow_authorized_active_corpus_not_retail_constants(tmp_path):
    client, store, _ = enterprise_admin(tmp_path)
    identity = store._load_identity('demo')
    expected = sorted({d.category for d in allowed_documents(SimpleNamespace(identity=identity), load_corpus(ENTERPRISE))})
    view = client.get('/api/admin/workspace/documents').json()
    assert view['categories'] == expected
    assert '产品技术' in expected and 'company' not in view['categories']


def test_chinese_category_draft_publish_source_and_retire_keep_original_taxonomy(tmp_path):
    client, _, headers = enterprise_admin(tmp_path)
    response = client.post('/api/admin/workspace/documents', headers=headers, json=payload('产品技术'))
    assert response.status_code == 200
    task = response.json()['task_id']
    assert client.post(f'/api/admin/workspace/documents/{task}/publish', headers=headers).status_code == 200
    listing = client.get('/api/admin/workspace/documents').json()
    own = next(t for t in listing['tasks'] if t['task_id'] == task)
    assert own['state'] == 'published'
    doc = next(d for d in listing['documents'] if d['title'] == '企业分类验收资料')
    assert doc['category'] == '产品技术' and len(listing['documents']) == 101
    source = client.get('/api/knowledge/library/' + doc['version_id'],
        params={'as_of': '2026-11-30', 'content_hash': doc['content_hash']})
    assert source.status_code == 200 and source.json()['category'] == '产品技术'
    assert client.post(f"/api/admin/workspace/documents/{doc['doc_id']}/{doc['version']}/retire",
        headers=headers, json={'expected_revision': listing['revision']}).status_code == 200
    assert client.get('/api/knowledge/library/' + doc['version_id'], params={'as_of': '2026-11-30'}).status_code == 404
    retained = client.get('/api/admin/workspace/documents').json()['documents']
    assert len(retained) == 101
    assert next(d for d in retained if d['version_id'] == doc['version_id'])['status'] == 'retired'


def test_out_of_taxonomy_or_retail_category_is_rejected_before_task_creation(tmp_path):
    client, _, headers = enterprise_admin(tmp_path)
    for category in ['company', '未配置分类']:
        response = client.post('/api/admin/workspace/documents', headers=headers, json=payload(category, category))
        assert response.status_code == 409
    assert client.get('/api/admin/workspace/documents').json()['tasks'] == []


def test_retired_baseline_categories_remain_available_for_replacement(tmp_path):
    client, _, headers = enterprise_admin(tmp_path)
    overview = client.get('/api/admin/workspace/documents').json()
    doc = next(d for d in overview['documents'] if d['category'] == '产品技术')
    assert client.post(f"/api/admin/workspace/documents/{doc['doc_id']}/{doc['version']}/retire",
        headers=headers, json={'expected_revision': overview['revision']}).status_code == 200
    assert '产品技术' in client.get('/api/admin/workspace/documents').json()['categories']


def test_category_choices_do_not_reveal_unreadable_corpus_categories(tmp_path):
    client, store, _ = enterprise_admin(tmp_path)
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET doc_scopes='employee',grant_revision=grant_revision+1 WHERE user_id='content_editor'")
    conn.commit()
    login = client.post('/api/auth/login', json={'username': 'content_editor', 'password': 'demo-content'})
    assert login.status_code == 200
    expected = {d.category for d in allowed_documents(SimpleNamespace(identity=store._load_identity('content_editor')), load_corpus(ENTERPRISE))}
    view = client.get('/api/admin/workspace/documents').json()
    assert set(view['categories']) == expected
    hidden = {d.category for d in load_corpus(ENTERPRISE)} - expected
    assert hidden and not hidden.intersection(view['categories'])


def test_prefixed_original_version_can_be_replaced_without_losing_historical_source(tmp_path):
    client, _, headers = enterprise_admin(tmp_path)
    before = client.get('/api/admin/workspace/documents').json()
    doc = next(d for d in before['documents'] if d['category'] == '产品技术' and d['version'].startswith('v'))
    parts = doc['version'][1:].split('.')
    parts[-1] = str(int(parts[-1]) + 1)
    new_version = 'v' + '.'.join(parts)
    draft = payload(doc['category'], 'prefixed-replacement')
    draft.update(doc_id=doc['doc_id'], version=new_version, title=doc['title'],
        source=doc['body'] + '\n\n# 新版补充\n原始凭证须保留备查。\n',
        read_scopes=doc['read_scopes'], effective_start='2027-01-01')
    response = client.post('/api/admin/workspace/documents', headers=headers, json=draft)
    assert response.status_code == 200
    task_id = response.json()['task_id']
    assert client.post('/api/admin/workspace/documents/' + task_id + '/publish', headers=headers).status_code == 200
    listing = client.get('/api/admin/workspace/documents').json()
    assert next(t for t in listing['tasks'] if t['task_id'] == task_id)['state'] == 'published'
    for when, version in [('2026-11-30', doc['version']), ('2027-01-02', new_version)]:
        business = client.get('/api/knowledge/library', params={'as_of': when}).json()['documents']
        chosen = [d for d in business if d['doc_id'] == doc['doc_id']]
        assert len(chosen) == 1 and chosen[0]['version'] == version
        source = client.get('/api/knowledge/library/' + chosen[0]['version_id'],
            params={'as_of': when, 'content_hash': chosen[0]['content_hash']})
        assert source.status_code == 200
        assert source.json()['body'] == (doc['body'] if version == doc['version'] else draft['source'])


def test_malformed_prefixed_version_is_still_rejected(tmp_path):
    client, _, headers = enterprise_admin(tmp_path)
    for version in ['v', 'vv3.2', 'v3.x', 'v3.2/../../x', '3.2.1.4']:
        draft = payload('产品技术', version)
        draft['version'] = version
        assert client.post('/api/admin/workspace/documents', headers=headers, json=draft).status_code == 409
