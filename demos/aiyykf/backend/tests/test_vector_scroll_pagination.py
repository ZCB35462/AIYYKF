from aiyykf.knowledge.vector import QdrantVectorStore


def test_scroll_continuation_is_sent_in_json_body(monkeypatch):
    store = QdrantVectorStore(collection='test-scroll')
    calls = []

    def request(method, path, body=None):
        calls.append((method, path, body))
        if len(calls) == 1:
            return {'result': {'points': [{'payload': {'point_key': 'old-a'}}], 'next_page_offset': 123}}
        return {'result': {'points': [{'payload': {'point_key': 'old-b'}}], 'next_page_offset': None}}

    monkeypatch.setattr(store, '_req', request)
    assert store._stale_keys(set()) == ['old-a', 'old-b']
    assert calls[1][1] == '/collections/test-scroll/points/scroll'
    assert calls[1][2]['offset'] == 123


def test_scroll_failure_aborts_replacement_before_any_deletion(monkeypatch):
    store = QdrantVectorStore(collection='test-scroll')
    calls = []

    def request(method, path, body=None):
        calls.append(method)
        raise RuntimeError('scroll unavailable')

    monkeypatch.setattr(store, '_req', request)
    import pytest
    with pytest.raises(RuntimeError, match='scroll unavailable'):
        store.replace_all([('new', [1.0], {})])
    assert calls == ['POST']
