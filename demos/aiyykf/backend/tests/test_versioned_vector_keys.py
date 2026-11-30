from dataclasses import replace
from types import SimpleNamespace

from aiyykf.core.assets import corpus_dir
from aiyykf.knowledge.corpus import load_corpus
from aiyykf.knowledge.answer import _chunks_for
from aiyykf.knowledge.pipeline import rebuild_vector_index, _dense_ranked


def test_two_versions_have_distinct_vector_points_but_keep_original_chunk_ids():
    doc = next(d for d in load_corpus(corpus_dir()) if d.doc_id == 'POL-LEAVE-002')
    newer = replace(doc, version='3.0', version_id=doc.doc_id + '@3.0')
    old_chunks, new_chunks = _chunks_for([doc]), _chunks_for([newer])
    assert old_chunks[0].chunk_id == new_chunks[0].chunk_id
    class Vector:
        read_only = False
        def available(self): return True
        def ensure_collection(self, **kwargs): pass
        def replace_all(self, points): self.points = {p[0]: p for p in points}
        def count(self): return len(self.points)
        def search(self, vector, k, allowed_ids=None):
            self.allowed = allowed_ids
            return [(key, 1.0, meta) for key, vec, meta in self.points.values() if allowed_ids is None or key in allowed_ids][:k]
    vector = Vector()
    provider = SimpleNamespace(profile_id='test', embed=lambda texts: [[1.0] for _ in texts])
    all_chunks = old_chunks + new_chunks
    result = rebuild_vector_index(all_chunks, provider, vector)
    assert result['points'] == len(all_chunks)
    vector.read_only = True
    vector.embedding_profile = 'test'
    ranked = _dense_ranked('年假', old_chunks, provider, vector_store=vector)
    assert ranked and {key for key, _ in ranked} <= {c.chunk_id for c in old_chunks}
    assert all('@2.0#' in key for key in vector.allowed)
    _dense_ranked('年假', new_chunks, provider, vector_store=vector)
    assert all('@3.0#' in key for key in vector.allowed)


def test_old_and_new_publication_markers_select_their_matching_key_schema(monkeypatch):
    import aiyykf.knowledge.publication_index as module
    marker = {'mode': 'vector', 'collection': 'test-published', 'embedding_profile': 'test'}
    monkeypatch.setattr(module, 'snapshot_marker', lambda app: marker)
    assert module.published_vector_store(SimpleNamespace()).versioned_keys is False
    marker['vector_key_schema'] = 'document_version'
    assert module.published_vector_store(SimpleNamespace()).versioned_keys is True
