from aiyykf.knowledge.answer import answer_policy_question
from aiyykf.core.assets import corpus_dir
import pytest


def test_cancellation_context_keeps_confirmation_condition_with_balance_rule():
    result=answer_policy_question('年假申请已批准但还没开始，现在撤销额度能退吗？',corpus_dir(),as_of='2026-11-25')
    packed='\n'.join(m['text'] for m in result['context_manifest'])
    assert '额度退回' in packed
    assert '「已审批」后撤销须主管确认' in packed
    assert any(c['doc_id']=='POL-LEAVE-002' and '主管确认' in c['snippet'] for c in result['citations'])


@pytest.mark.parametrize('verb', ['撤销', '取消'])
def test_model_receives_both_approval_and_refund_condition_without_invented_rule(verb):
    from aiyykf.agents.model_gateway import ModelReply
    from types import SimpleNamespace
    prompts=[]
    gateway=SimpleNamespace(is_stub=False,respond=lambda messages,*a,**k:prompts.append(messages) or ModelReply(content='已审批后撤销须主管确认；开始日前撤销额度退回 [1][2]。',model='offline-replay'))
    result=answer_policy_question(f'年假申请已批准但还没开始，现在{verb}额度能退吗？',corpus_dir(),as_of='2026-11-25',model_gateway=gateway)
    assert prompts
    user='\n'.join(m.get('content','') for m in prompts[0] if m['role']=='user')
    assert '主管确认' in user and '额度退回' in user
    assert '主管确认' in result['answer']


@pytest.mark.parametrize('verb', ['取消', '撤销'])
def test_saved_bge_ranking_keeps_prerequisite_for_equivalent_operations(monkeypatch, verb):
    from aiyykf.knowledge.pipeline import RetrievedChunk
    observed = []

    def saved_ranking(query, chunks, profile, **kwargs):
        by_id = {c.chunk_id: c for c in chunks}
        ids = [f'POL-LEAVE-002#{i}' for i in (6, 5, 3, 2, 1)]
        assert all(key in by_id for key in ids)
        observed.extend(ids)
        return [RetrievedChunk(chunk_id=key, doc_id=by_id[key].doc_id, text=by_id[key].text,
            score=1.0 / (rank + 1), score_kind='rrf', mode='E2', profile_id='saved-bge-ranking',
            embedding_profile='openai-compatible/bge-m3', rerank_profile=None) for rank, key in enumerate(ids)]

    monkeypatch.setattr('aiyykf.knowledge.answer.hybrid_retrieve', saved_ranking)
    result = answer_policy_question(f'已批的年休假尚未休，想{verb}，需要谁同意，天数会返还吗？',
        corpus_dir(), as_of='2026-11-25')
    assert observed
    manifest = result['context_manifest']
    packed = '\n'.join(m['text'] for m in manifest)
    assert '主管确认' in packed and '额度退回' in packed
    assert len(manifest) <= 5
    assert sum(m['doc_id'] == 'POL-LEAVE-002' for m in manifest) <= 2
    assert all(m['chunk_id'] in observed for m in manifest)
    assert all(m['version_id'] == 'POL-LEAVE-002@2.0' for m in manifest)


def test_synonym_does_not_retrieve_without_current_document_scope(monkeypatch):
    from aiyykf.core.contracts import RequestContext
    from aiyykf.core.identity import Identity
    def forbidden(*args, **kwargs):
        pytest.fail('no authorized documents must not retrieve')
    monkeypatch.setattr('aiyykf.knowledge.answer.hybrid_retrieve', forbidden)
    ctx = RequestContext(identity=Identity(user_id='no-grants'), trace_id='no-grants')
    result = answer_policy_question('已批年假想取消，需要谁同意？', corpus_dir(), ctx=ctx, as_of='2026-11-25')
    assert not result['context_manifest'] and not result['citations']
