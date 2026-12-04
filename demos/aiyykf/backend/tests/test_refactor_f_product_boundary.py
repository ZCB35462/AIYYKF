from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.main import create_app


def product(tmp_path):
    store=AccountStore(tmp_path/'var/app_state.sqlite')
    store.seed_demo_accounts()
    settings=replace(Settings.for_test(tmp_path,dependencies_ready=True),legacy_engineering_http=False)
    client=TestClient(create_app(settings,account_store=store))
    auth=client.post('/api/auth/login',json={'username':'demo','password':'demo'}).json()
    return client,{'X-CSRF-Token':auth['csrf_token']}


@pytest.mark.parametrize('method,path',[
    ('POST','/api/assistant/ask'),('POST','/api/knowledge/procedure'),
    ('POST','/api/admin/datasets/jobs'),('POST','/api/admin/datasets/activate'),
    ('POST','/api/knowledge/documents/publish'),('POST','/api/knowledge/documents/retire'),
    ('GET','/api/knowledge/documents/status'),('POST','/api/knowledge/documents/candidates'),
    ('POST','/api/admin/knowledge/reindex'),('POST','/api/admin/settings/retrieval/switch'),
    ('POST','/api/admin/settings/knowledge/chunking/publish'),('POST','/api/admin/config/activate'),
])
def test_product_closes_legacy_routes_before_any_side_effect(tmp_path,method,path):
    client,headers=product(tmp_path)
    response=client.request(method,path,headers=headers,**({'json':{}} if method!='GET' else {}))
    assert response.status_code==410,response.text
    assert response.json()['error']['code']=='ENTRY_RETIRED'
    assert response.json()['error']['replacement'].startswith('/api/')
    assert client.app.state.maintenance_store.list('data')==[]


def test_legacy_denial_respects_auth_and_csrf_and_hides_payload(tmp_path):
    client,headers=product(tmp_path)
    assert client.post('/api/knowledge/documents/publish',json={}).status_code==403
    client.cookies.clear()
    assert client.post('/api/knowledge/documents/publish',headers=headers,json={}).status_code==401


@pytest.mark.parametrize('body',[{'embedding':{'provider':'hash'}},{'purposes':{'embedding':{'model':'new'}}},{'purposes':{'rerank':{'model':'new'}}}])
def test_old_put_cannot_activate_embedding_or_hidden_purpose(tmp_path,body):
    client,headers=product(tmp_path)
    before=client.app.state.runtime_config.snapshot()
    response=client.put('/api/admin/settings',headers=headers,json=body)
    assert response.status_code==410
    assert client.app.state.runtime_config.snapshot()==before


def test_chat_settings_and_new_maintenance_routes_remain_available(tmp_path):
    client,headers=product(tmp_path)
    assert client.put('/api/admin/settings',headers=headers,json={'model':{'model':'chat'},'purposes':{'chat':{'model':'chat'}}}).status_code==200
    assert client.get('/api/admin/workspace/accounts').status_code==200
    assert client.get('/api/admin/workspace/embedding').status_code==200
    assert client.get('/api/admin/workspace/data/template').status_code==200


def test_settings_product_policy_is_default_and_test_compatibility_is_explicit(tmp_path):
    assert Settings(root=tmp_path).legacy_engineering_http is False
    assert Settings.for_test(tmp_path,dependencies_ready=True).legacy_engineering_http is True
