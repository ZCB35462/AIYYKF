from types import SimpleNamespace


def test_published_dense_index_is_readonly_and_search_is_restricted_to_authorized_chunks():
    from aiyykf.knowledge.pipeline import _dense_ranked
    from aiyykf.knowledge.splitters import Chunk
    calls=[]
    class Vector:
        read_only=True
        def available(self):return True
        def ensure_collection(self,**kwargs):pass
        def count(self):return 2
        def replace_all(self,*args):raise AssertionError('published collections must never be rebuilt by a query')
        def search(self,vector,*,k,allowed_ids=None):
            calls.append(allowed_ids)
            return [('other',0.99,{}),('c',0.8,{})]
    provider=SimpleNamespace(profile_id='test',embed=lambda texts:[[1.0] for _ in texts])
    chunk=Chunk(chunk_id='c',doc_id='d',text='授权原文',start=0,end=4,ordinal=0)
    result=_dense_ranked('问题',[chunk],provider,vector_store=Vector())
    assert result==[('c',0.8)]
    assert calls==[['c']]


def test_qdrant_readonly_search_uses_server_side_point_id_filter(monkeypatch):
    from aiyykf.knowledge.vector import QdrantVectorStore,_stable_id
    store=QdrantVectorStore()
    calls=[]
    monkeypatch.setattr(store,'_req',lambda method,path,body=None:calls.append(body) or {'result':[]})
    assert store.search([1.0],k=1,allowed_ids=['permitted'])==[]
    assert calls[0]['filter']=={'must':[{'has_id':[_stable_id('permitted')]}]}
