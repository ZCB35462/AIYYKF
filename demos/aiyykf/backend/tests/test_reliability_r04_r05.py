import json
from types import SimpleNamespace

import pytest

from aiyykf.core.runtime_config import RuntimeConfigStore
from aiyykf.knowledge.embeddings import HashEmbeddingProvider
from aiyykf.knowledge.pipeline import rebuild_vector_index
from test_knowledge_index_selfheal import FakeVectorStore, _corpus, _ensure, _material
from test_refactor_b_ask_resume import app_client, login


def test_actual_version_list_only_contains_displayed_citations(monkeypatch):
    from test_used_policy_citations import ranked_candidates, gateway, QUESTION
    from aiyykf.knowledge.answer import answer_policy_question
    from aiyykf.core.assets import corpus_dir
    ranked_candidates(monkeypatch)
    result = answer_policy_question(QUESTION, corpus_dir(), as_of='2026-11-25', model_gateway=gateway('主管确认[2]。'))
    cited = {(c['doc_id'], c['version']) for c in result['citations']}
    context = result['version_context']
    assert {(v['doc_id'], v['version']) for v in context['used_versions']} == cited
    assert len(context['applicable_versions']) > len(context['used_versions'])
    assert len(result['dependencies']) > len(cited)


@pytest.mark.parametrize('observation', [None, 'exception'])
def test_unknown_count_never_invokes_embedding_or_rebuild(tmp_path, observation):
    runtime = RuntimeConfigStore(tmp_path / 'state.sqlite')
    root = _corpus(tmp_path)
    class Unknown(FakeVectorStore):
        def count(self):
            if observation == 'exception':
                raise TimeoutError('private endpoint')
            return None
    store = Unknown()
    store.points['old'] = ([1.0], {'doc_id': 'old'})
    result = _ensure(root, store, runtime)
    assert result['rebuilt'] is False and result['reason'] == 'point_count_unknown'
    assert list(store.points) == ['old']
    assert runtime.get('knowledge.index.last_built_at') is None


def test_readonly_published_index_cannot_be_rebuilt_in_place(tmp_path):
    runtime = RuntimeConfigStore(tmp_path / 'state.sqlite')
    store = FakeVectorStore()
    store.read_only = True
    store.points['old'] = ([1.0], {'doc_id': 'old'})
    result = _ensure(_corpus(tmp_path), store, runtime)
    assert result['reason'] == 'readonly_index_requires_candidate' and not result['rebuilt']
    assert list(store.points) == ['old']


@pytest.mark.parametrize('vectors', [[], [[1.0]], [[1.0], [1.0, 2.0]], [[float('nan')], [1.0]]])
def test_bad_embedding_batches_cannot_mutate_the_index(tmp_path, vectors):
    chunks = _material(_corpus(tmp_path))['chunks']
    assert len(chunks) == 2
    store = FakeVectorStore()
    store.points['original'] = ([1.0], {})
    provider = SimpleNamespace(embed=lambda _: vectors)
    with pytest.raises(ValueError):
        rebuild_vector_index(chunks, provider, store)
    assert list(store.points) == ['original'] and store.dim is None


def test_internal_period_without_events_is_not_assumed_complete_or_zero(tmp_path, monkeypatch):
    import sqlite3
    client, _ = app_client(tmp_path)
    csrf = login(client)
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        conn.execute("UPDATE cash_events SET occurred_at='2026-03-10T12:00:00' WHERE occurred_at LIKE '2026-02%'")
    monkeypatch.setattr('aiyykf.analysis.graph.run_analysis', lambda *a, **k: pytest.fail('no records should be caught before model'))
    body = client.post('/api/analysis/ask', headers={'X-CSRF-Token': csrf},
        json={'question': '2026年2月支付金额是多少？'}).json()
    assert body['error_code'] == 'REQUESTED_PERIOD_NO_EVENTS'
    assert '没有匹配的现金事件' in body['answer'] and '零' in body['answer']


def test_missing_dataset_returns_stable_diagnostic_before_model(tmp_path, monkeypatch):
    client, _ = app_client(tmp_path)
    csrf = login(client)
    del client.app.state.business_db_path
    monkeypatch.setattr('aiyykf.analysis.graph.run_analysis', lambda *a, **k: pytest.fail('missing dataset'))
    response = client.post('/api/analysis/ask', headers={'X-CSRF-Token': csrf}, json={'question': '本月净收款'})
    assert response.status_code == 409 and response.json()['error']['code'] == 'DATASET_MISSING'


def test_real_zero_and_partial_period_still_enter_normal_execution(tmp_path, monkeypatch):
    import sqlite3
    client, _ = app_client(tmp_path)
    csrf = login(client)
    with sqlite3.connect(client.app.state.business_db_path) as conn:
        conn.execute('UPDATE cash_events SET amount_cent=0')
    seen = []
    monkeypatch.setattr('aiyykf.analysis.graph.run_analysis', lambda *a, **k: seen.append(k['question']) or {
        'status': 'needs_clarification', 'content': 'test', 'observations': [], 'facts': {}, 'model_requests': 0})
    for question in ['2026年2月支付金额是多少？', '2026年1月至3月净收款是多少？', '2026年2月库存是多少？']:
        assert client.post('/api/analysis/ask', headers={'X-CSRF-Token': csrf}, json={'question': question, 'use_real_model': False}).status_code == 200
    assert len(seen) == 3


@pytest.mark.parametrize('failure', [None, 'embedding', 'partial_write', 'concurrent'])
def test_startup_candidate_isolated_verified_and_compare_swapped(tmp_path, monkeypatch, failure):
    from aiyykf.knowledge.startup_repair import repair_startup_index
    from aiyykf.knowledge.publication_index import snapshot_marker
    root = _corpus(tmp_path)
    runtime = RuntimeConfigStore(tmp_path / 'state.sqlite')
    old = FakeVectorStore()
    old.collection = 'old-original'
    old.points['old'] = ([1.0], {'doc_id': 'old'})
    runtime.set('model.api_key', 'private-test-only')
    stores = {}
    def factory(name):
        candidate = FakeVectorStore()
        candidate.collection = name
        stores[name] = candidate
        if failure == 'partial_write':
            def broken(points):
                candidate.points['partial'] = points[0][1:]
                raise RuntimeError('private URL should not be recorded')
            candidate.replace_all = broken
        return candidate
    app = SimpleNamespace(state=SimpleNamespace(corpus_dir=root, runtime_config=runtime, publication_vector_factory=factory))
    class Provider(HashEmbeddingProvider):
        def embed(self, texts):
            if failure == 'embedding':
                raise RuntimeError('private URL')
            if failure == 'concurrent':
                runtime.set('maintenance.embedding_revision', '8')
            return super().embed(texts)
    provider = Provider()
    monkeypatch.setattr('aiyykf.knowledge.embeddings.get_embedding_provider', lambda **_: provider)
    report = repair_startup_index(app, runtime, provider, old, _material(root, runtime))
    assert list(old.points) == ['old']
    assert runtime.get('model.api_key') == 'private-test-only'
    if failure:
        assert not report['rebuilt'] and report['reason'] == 'candidate_not_enabled'
        assert runtime.get('maintenance.embedding_index') is None
        assert 'private URL' not in json.dumps(report)
        if failure != 'concurrent':
            again = repair_startup_index(app, runtime, provider, old, _material(root, runtime))
            assert again['reason'] == 'previous_candidate_failed' and not again['rebuilt']
            assert len(stores) == 1
    else:
        assert report['rebuilt'] and report['reason'] == 'fingerprint_changed'
        selected = snapshot_marker(app)
        assert selected['collection'] != old.collection
        current = stores[selected['collection']]
        assert current.count() == selected['chunks'] == 2
        again = repair_startup_index(app, runtime, provider, current, _material(root, runtime), selected)
        assert again['reason'] == 'fingerprint_match' and not again['rebuilt']
        assert len(stores) == 1
        # A new document version with unchanged prose must not reuse old vector keys.
        file = root / 'd1.md'
        file.write_text(file.read_text(encoding='utf-8').replace('version: "1.0"', 'version: "2.0"'), encoding='utf-8')
        repaired = repair_startup_index(app, runtime, provider, current, _material(root, runtime))
        assert repaired['rebuilt'] and repaired['candidate_collection'] != selected['collection']
        assert any(k.startswith('DOC-1@2.0#') for k in stores[repaired['candidate_collection']].points)
        assert current.count() == 2


def test_startup_legacy_same_fingerprint_count_failure_is_diagnostic_only(tmp_path, monkeypatch):
    from aiyykf.knowledge.startup_repair import repair_startup_index
    from aiyykf.knowledge.pipeline import compute_index_fingerprint
    runtime = RuntimeConfigStore(tmp_path / 'state.sqlite')
    root = _corpus(tmp_path)
    material = _material(root, runtime)
    provider = HashEmbeddingProvider()
    fingerprint = compute_index_fingerprint(pack_id=material['pack_id'], docs=material['docs'],
        chunking_fp=material['chunking_fp'], embedding_profile=provider.profile_id)
    runtime.set('knowledge.index.fingerprint', fingerprint)
    runtime.set('knowledge.index.last_built_at', 'original-time')
    vector = SimpleNamespace(collection='old', count=lambda: None, collection_exists=lambda: None)
    app = SimpleNamespace(state=SimpleNamespace(corpus_dir=root, runtime_config=runtime))
    report = repair_startup_index(app, runtime, provider, vector, material)
    assert report['reason'] == 'point_count_unknown' and report['points_before'] is None
    assert runtime.get('knowledge.index.last_built_at') == 'original-time'
    assert not (tmp_path / 'maintenance-data').exists()


def test_startup_fingerprint_change_uses_stored_selector_for_diagnostics(tmp_path, monkeypatch):
    from aiyykf.knowledge import pipeline

    root = _corpus(tmp_path)
    runtime = RuntimeConfigStore(tmp_path / 'state.sqlite')
    runtime.set('embedding.provider', 'hash')
    runtime.set('maintenance.embedding_index', json.dumps({
        'mode': 'vector',
        'collection': 'old-published',
        'fingerprint': 'old-fingerprint',
        'chunks': 2,
        'embedding_profile': 'hash-v1',
        'vector_key_schema': 'document_version',
        'corpus_signature': 'stale-copy',
    }))
    captured = {}

    class Store:
        def __init__(self, **kwargs):
            self.collection = kwargs.get('collection', 'aiyykf-chunks')

    def repair(_app, _runtime, _provider, vector, material, marker):
        captured.update(vector=vector, marker=marker)
        return {'rebuilt': True, 'reason': 'fingerprint_changed'}

    monkeypatch.setattr(pipeline, 'QdrantVectorStore', Store)
    monkeypatch.setattr('aiyykf.knowledge.startup_repair.repair_startup_index', repair)
    app = SimpleNamespace(state=SimpleNamespace(
        corpus_dir=root,
        runtime_config=runtime,
        vector_store=None,
    ))
    result = pipeline.startup_index_self_heal(app, runtime)
    assert result['reason'] == 'fingerprint_changed'
    assert captured['vector'].collection == 'old-published'
    assert captured['marker']['collection'] == 'old-published'


def test_default_api_retrieval_never_rewrites_the_shared_corpus(monkeypatch):
    from aiyykf.api.knowledge import _vector_store
    vector = SimpleNamespace(available=lambda: True, detect_versioned_keys=lambda: True)
    monkeypatch.setattr('aiyykf.knowledge.vector.QdrantVectorStore', lambda **kwargs: vector)
    app = SimpleNamespace(state=SimpleNamespace())
    monkeypatch.setattr('aiyykf.knowledge.publication_index.snapshot_marker', lambda _: None)
    result = _vector_store(SimpleNamespace(app=app))
    assert result.read_only is True and result.versioned_keys is True


def test_default_api_retrieval_keeps_reachable_store_when_key_schema_is_unknown(monkeypatch):
    from aiyykf.api.knowledge import _vector_store

    def unknown():
        raise TimeoutError('private endpoint')

    vector = SimpleNamespace(available=lambda: True, detect_versioned_keys=unknown)
    monkeypatch.setattr('aiyykf.knowledge.vector.QdrantVectorStore', lambda **kwargs: vector)
    app = SimpleNamespace(state=SimpleNamespace())
    monkeypatch.setattr('aiyykf.knowledge.publication_index.snapshot_marker', lambda _: None)
    result = _vector_store(SimpleNamespace(app=app))
    assert result is vector
    assert result.read_only is True and result.versioned_keys is None


def test_no_tool_answer_has_stable_failure_reason_and_safe_audit(tmp_path, monkeypatch):
    from aiyykf.agents.model_gateway import ModelGateway, ModelReply
    client, _ = app_client(tmp_path)
    csrf = login(client)
    monkeypatch.setattr(ModelGateway, 'respond', lambda *a, **k: ModelReply(content='金额为12345元。', model='offline-test'))
    body = client.post('/api/analysis/ask', headers={'X-CSRF-Token': csrf},
        json={'question': '2026年2月支付金额是多少？', 'use_real_model': False}).json()
    assert body['state'] == 'ungrounded' and body['error_code'] == 'ANSWER_WITHOUT_QUERY_EVIDENCE'
    assert not body['answer_result_id'] and not body['facts']
    audit = [a for a in client.app.state.audit.entries() if a['action'] == 'analysis.ask'][-1]
    assert audit['safe_details']['decision'] == 'ANSWER_WITHOUT_QUERY_EVIDENCE'
    assert audit['safe_details']['tool_steps'] == []


@pytest.mark.parametrize('question', ['他这个月实际报销金额是多少？', '工号E001本月实际工资发了多少？'])
def test_other_employee_amount_is_not_a_policy_question(question):
    from aiyykf.core.question_intent import knowledge_boundary
    assert knowledge_boundary(question)['mode'] == 'unsupported'


def test_aggregate_other_expenses_are_not_a_personal_record():
    from aiyykf.core.question_intent import is_personal_amount
    assert not is_personal_amount('其他报销金额合计多少？')


def test_same_body_new_version_requires_a_new_index_identity(tmp_path):
    from dataclasses import replace
    from aiyykf.knowledge.pipeline import compute_index_fingerprint
    docs = _material(_corpus(tmp_path))['docs']
    def fingerprint(items):
        return compute_index_fingerprint(pack_id='stable', docs=items, chunking_fp='same', embedding_profile='same')
    assert fingerprint(docs) != fingerprint([replace(d, version='2.0') for d in docs])
