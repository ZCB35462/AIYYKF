import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from aiyykf.agents.model_gateway import ModelReply
from aiyykf.knowledge.procedure import extract_procedure


def base():
    return {'mode':'answered','answer':'已回答','citations':[{'doc_id':'p','version':'1','version_id':'p@1','chunk_id':'c'}],
        'retrieved':[{'doc_id':'p','chunk_id':'c','snippet':'病假连续两天及以上：医疗机构出具的证明或挂号/缴费凭证。'}],
        'context_manifest':[{'doc_id':'p','chunk_id':'c','version_id':'p@1','text':'病假连续两天及以上：医疗机构出具的证明或挂号/缴费凭证。'}],
        'dependencies':[{'version_id':'p@1','content_hash':'hash'}]}


def extract(content,**extra):
    gateway=SimpleNamespace(is_stub=False,respond=lambda *a,**k:ModelReply(content=content,model='offline-replay',**extra))
    return extract_procedure('病假两天需要什么材料',Path('unused'),gateway=gateway,base_result=base(),strict_grounding=True)


def test_prompt_requires_verbatim_evidence_instead_of_paraphrased_material_names():
    from aiyykf.knowledge.procedure import _build_prompt
    prompt=_build_prompt('材料',base()['retrieved'],base()['context_manifest'])
    assert 'text 必须逐字摘录' in prompt
    assert '连续子串' in prompt


def test_paraphrased_item_is_rejected_with_safe_grounding_diagnostic():
    result=extract(json.dumps({'materials':[{'text':'医疗证明或挂号缴费凭证','citation':1}]}))
    assert result['mode']=='no_procedure'
    assert result['diagnostics']['grounded_items']==0
    assert result['diagnostics']['unsupported_items']==1
    assert result['diagnostics']['reason']=='no_grounded_items'
    assert '医疗' not in json.dumps(result['diagnostics'],ensure_ascii=False)


def test_verbatim_item_becomes_real_cited_material():
    text='医疗机构出具的证明或挂号/缴费凭证'
    result=extract(json.dumps({'materials':[{'text':text,'citation':1}]}))
    assert result['mode']=='structured'
    assert result['materials']==[{'text':text,'citation':1,'doc_id':'p','chunk_id':'c','version_id':'p@1'}]
    assert result['diagnostics']['reason']=='grounded'


@pytest.mark.parametrize('content,reason',[('not JSON','invalid_json'),('{"materials":[]}','no_items'),('{"materials":[{"text":"x","citation":99}]}','no_valid_citations')])
def test_distinguishes_json_empty_and_citation_failures(content,reason):
    assert extract(content)['diagnostics']['reason']==reason


def test_truncated_extraction_is_never_presented_as_complete():
    result=extract('{"materials":[{"text":"医疗机构出具的证明","citation":1}]}',truncated=True)
    assert result['mode']=='fallback_text'
    assert result['diagnostics']['reason']=='model_truncated'


def test_boolean_citation_is_not_an_integer_citation():
    result=extract('{"materials":[{"text":"医疗机构出具的证明","citation":true}]}')
    assert result['materials']==[]


def test_api_persists_safe_failure_reason_without_model_output_or_source(tmp_path,monkeypatch):
    from test_refactor_b_ask_resume import app_client,login
    client,_=app_client(tmp_path)
    csrf=login(client)
    monkeypatch.setattr('aiyykf.api.knowledge.answer_policy_question',lambda *a,**k:base())
    monkeypatch.setattr('aiyykf.knowledge.procedure.extract_procedure',lambda *a,**k:extract('{"materials":[{"text":"医疗证明","citation":1}]}'))
    response=client.post('/api/knowledge/ask',headers={'X-CSRF-Token':csrf},json={'question':'需要什么材料','use_real_model':False})
    assert response.status_code==200
    assert response.json()['guidance'] is None
    events=[e for e in client.app.state.audit.entries() if e['action']=='knowledge.guidance']
    assert len(events)==1
    assert events[0]['outcome']=='no_grounded_items'
    assert '医疗' not in json.dumps(events[0]['safe_details'],ensure_ascii=False)


def test_api_returns_grounded_checklist_with_the_same_retrieval_and_saves_it(tmp_path,monkeypatch):
    from test_refactor_b_ask_resume import app_client,login
    client,_=app_client(tmp_path)
    csrf=login(client)
    source=base();calls=[]
    monkeypatch.setattr('aiyykf.api.knowledge.answer_policy_question',lambda *a,**k:calls.append(1) or source)
    from aiyykf.core.dependencies import get_model_gateway
    gateway=SimpleNamespace(is_stub=False,execution_kind='test-double',respond=lambda *a,**k:ModelReply(
        content='{"materials":[{"text":"医疗机构出具的证明或挂号/缴费凭证","citation":1}]}',model='offline-replay'))
    client.app.dependency_overrides[get_model_gateway]=lambda:gateway
    response=client.post('/api/knowledge/ask',headers={'X-CSRF-Token':csrf},json={'question':'需要什么材料'})
    assert response.status_code==200
    body=response.json()
    assert body['guidance']['materials'][0]['version_id']=='p@1'
    assert body['history_saved'] and body['thread_id']
    assert calls==[1]
    events=[e for e in client.app.state.audit.entries() if e['action']=='knowledge.guidance']
    assert events[0]['outcome']=='grounded'
