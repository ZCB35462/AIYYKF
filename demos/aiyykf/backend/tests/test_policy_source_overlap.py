from dataclasses import replace
from types import SimpleNamespace

from aiyykf.agents.model_gateway import ModelReply
from aiyykf.core.assets import corpus_dir
from aiyykf.knowledge.answer import _conflict_categories, answer_policy_question
from aiyykf.knowledge.corpus import load_corpus


def test_two_chapters_of_one_version_are_not_two_concurrent_policies():
    doc = next(d for d in load_corpus(corpus_dir()) if d.doc_id == 'POL-LEAVE-002')
    assert _conflict_categories([doc, doc]) == set()


def test_distinct_applicable_versions_remain_visible():
    doc = next(d for d in load_corpus(corpus_dir()) if d.doc_id == 'POL-LEAVE-002')
    assert _conflict_categories([doc, replace(doc, version='3.0')]) == {'leave'}


def test_generation_is_not_told_single_leave_version_has_a_conflict():
    seen = []
    gateway = SimpleNamespace(is_stub=False, respond=lambda messages: seen.extend(messages) or
        ModelReply(content='开始日前撤销额度退回，已审批撤销须主管确认[1][2]。', model='offline-replay'))
    result = answer_policy_question('年假申请已批准但还没开始，现在取消额度能退吗？', corpus_dir(),
        as_of='2026-11-25', model_gateway=gateway)
    assert result['mode'] == 'answered'
    material = seen[-1]['content']
    assert '版本冲突' not in material
    assert '注意：存在多个同时生效的制度版本' not in material
    assert '主管确认' in material and '额度退回' in material


def test_different_policies_same_category_do_not_claim_contradictory_versions(monkeypatch):
    import aiyykf.knowledge.answer as module
    from aiyykf.knowledge.pipeline import RetrievedChunk
    doc = next(d for d in load_corpus(corpus_dir()) if d.doc_id == 'POL-LEAVE-002')
    other = replace(doc, doc_id='POL-OTHER-LEAVE', title='其他休假规则', version='1.0',
        body='# 休假\n休假开始前取消额度退回，需主管确认。')
    monkeypatch.setattr(module, 'load_corpus', lambda _: [doc, other])
    def ranked(question, pool, profile, **kwargs):
        chosen = [next(c for c in pool if c.doc_id == d.doc_id) for d in [doc, other]]
        return [RetrievedChunk(chunk_id=c.chunk_id, doc_id=c.doc_id, text=c.text, score=1/(i+1),
            score_kind='rrf', mode='E2', profile_id='replay', embedding_profile=None, rerank_profile=None)
            for i, c in enumerate(chosen)]
    monkeypatch.setattr(module, 'hybrid_retrieve', ranked)
    seen = []
    gateway = SimpleNamespace(is_stub=False, respond=lambda messages: seen.extend(messages) or
        ModelReply(content='请核对两份休假规则的适用范围[1][2]。', model='offline-replay'))
    result = answer_policy_question('休假规则有哪些？', corpus_dir(), as_of='2026-11-25', model_gateway=gateway)
    assert len(result['citations']) == 2
    assert '并列' in seen[-1]['content']
    assert '版本冲突' not in seen[-1]['content']
    assert '注意：存在多个同时生效的制度版本' not in seen[-1]['content']


def test_stale_date_note_is_not_rewritten_as_version_conflict():
    from aiyykf.knowledge.answer import _compose_model_answer
    seen = []
    gateway = SimpleNamespace(respond=lambda messages: seen.extend(messages) or ModelReply(content='需要核对事项日期[1]。', model='offline-replay'))
    note = '注意：此条款的适用日期需要核对。\n'
    citation = {'doc_id': 'POL-TEST', 'chunk_id': 'c1', 'title': '测试', 'version': '1.0', 'effective_range': '2026', 'snippet': '测试原文'}
    assert _compose_model_answer('事项日期？', [citation], note, gateway)
    assert seen[-1]['content'].startswith(note)
    assert '多个同时生效' not in seen[-1]['content']
