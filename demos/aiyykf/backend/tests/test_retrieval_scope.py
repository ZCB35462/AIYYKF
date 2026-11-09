"""A9: the retrieval scope, tested on its own.

Plan 03 (T06) promised 'tests/test_retrieval_scope.py' and named it in
the acceptance command. The file never existed.

"Scope" is the question *who is allowed to see this document*. It is the
one thing in a RAG system that is not about quality at all — it is about
not leaking the wrong document to the wrong person.

So this file is mostly about the negative space:

    a document outside the reader's scope must be **absent** from the
    result — not ranked low, not filtered later, absent.

The distinction matters: "ranked low" still means it was retrieved, and
could still reach a log, a cache, or a token count.
"""

from __future__ import annotations

from aiyykf.knowledge.answer import _visible_docs
from aiyykf.knowledge.corpus import DocumentMeta, allowed_documents
from aiyykf.knowledge.pipeline import RetrievalProfile, hybrid_retrieve, result_profile_id
from aiyykf.knowledge.splitters import Chunk, chunk_document
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity


def _doc(doc_id: str, scopes: tuple[str, ...], body: str) -> DocumentMeta:
    return DocumentMeta(
        doc_id=doc_id,
        version="v1",
        title=doc_id,
        category="leave",
        status="active",
        effective_range="2026-01-01~",
        applicability_event="x",
        read_scopes=scopes,
        content_hash="h",
        source_path="<memory>",
        body=body,
    )


def _ctx(scopes: frozenset[str]) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"ask_documents"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=scopes,
        ),
        release_id="rel-1",
        trace_id="t-scope",
    )


def _chunk(doc_id: str, text: str) -> Chunk:
    return Chunk(
        chunk_id=f"{doc_id}-c1",
        doc_id=doc_id,
        text=text,
        start=0,
        end=len(text),
        ordinal=0,
    )


# ---------------------------------------------------------------------------
# the scope filter
# ---------------------------------------------------------------------------


def test_a_document_in_scope_is_visible() -> None:
    docs = [
        _doc("a", ("CN-ALL",), "公开制度。\n"),
        _doc("b", ("CN-EAST",), "华东制度。\n"),
    ]
    visible = _visible_docs(docs, _ctx(frozenset({"CN-ALL"})))
    assert {d.doc_id for d in visible} == {"a"}


def test_a_document_out_of_scope_is_not_visible() -> None:
    """越权的文档必须**不在结果里**，不是排在后面。"""
    docs = [
        _doc("a", ("CN-ALL",), "公开制度。\n"),
        _doc("b", ("CN-EAST",), "华东制度。\n"),
    ]
    visible = _visible_docs(docs, _ctx(frozenset({"CN-NORTH"})))
    assert "b" not in {d.doc_id for d in visible}


def test_a_reader_with_no_declared_scope_is_denied_by_default() -> None:
    """【K01 改断言】空 doc_scopes = 默认拒绝，不再是「看全库」。

    安全理由：旧期望把「没有声明范围」当内部调用不做过滤 —— 任何
    未授权账号都能读到全部制度正文（空权限=全库是权限倒挂）。K01 起
    文档缺 scope 默认拒绝，只有显式 `*` 才是全库授权。独立拒绝测试见
    tests/test_m0_knowledge_scope.py（空范围/无身份/撤权/无权文档四条）。
    """
    docs = [_doc("a", ("CN-EAST",), "华东制度。\n")]
    visible = _visible_docs(docs, _ctx(frozenset()))
    assert visible == [], "空范围读者必须看不见任何文档"
    assert allowed_documents(_ctx(frozenset()), docs) == []


def test_a_wildcard_scope_sees_everything() -> None:
    docs = [_doc("a", ("CN-EAST",), "华东制度。\n")]
    visible = _visible_docs(docs, _ctx(frozenset({"*"})))
    assert {d.doc_id for d in visible} == {"a"}


def test_a_document_with_no_scope_is_never_visible() -> None:
    """没有可读范围的文档 —— 谁都不能看。"""
    docs = [_doc("a", (), "没有范围的文档。\n")]
    visible = _visible_docs(docs, _ctx(frozenset({"CN-ALL"})))
    assert "a" not in {d.doc_id for d in visible}


def test_a_document_visible_in_any_one_of_the_readers_scopes() -> None:
    """多个范围是「或」的关系，不是「与」。"""
    docs = [_doc("a", ("CN-EAST",), "华东制度。\n")]
    visible = _visible_docs(docs, _ctx(frozenset({"CN-NORTH", "CN-EAST"})))
    assert {d.doc_id for d in visible} == {"a"}


def test_no_context_is_internal_only_and_unscoped_reads_are_denied() -> None:
    """【K01 改断言】「无上下文不过滤」不再是无权读者的后门。

    安全理由：授权判定只有一个服务端出口（corpus.allowed_documents），
    它对**无身份**调用默认拒绝 —— 没有主体就没有读取权（失败关闭）。
    `_visible_docs(..., None)` 的不过滤语义只保留给无用户主体的内部调用
    （procedure/评测脚本）；对外 HTTP 路径永远构造带身份的 RequestContext
    （api/knowledge.py），带身份但空范围一律拒绝。三条独立拒绝测试见
    tests/test_m0_knowledge_scope.py。
    """
    docs = [_doc("a", ("CN-EAST",), "华东制度。\n")]
    # canonical 过滤器：无身份 → 拒绝
    assert allowed_documents(None, docs) == []
    # 内部调用（无用户主体）保留不过滤；带身份空范围 → 拒绝
    assert _visible_docs(docs, None) == docs
    assert _visible_docs(docs, _ctx(frozenset())) == []


# ---------------------------------------------------------------------------
# the retrieval layer
# ---------------------------------------------------------------------------


def test_retrieval_returns_nothing_for_an_empty_pool() -> None:
    profile = RetrievalProfile(mode="E0")
    assert hybrid_retrieve("问题", [], profile, k=5) == []


def test_retrieval_rejects_a_non_positive_k() -> None:
    profile = RetrievalProfile(mode="E0")
    try:
        hybrid_retrieve("问题", [_chunk("a", "文本")], profile, k=0)
    except ValueError:
        pass
    else:
        raise AssertionError("k=0 应该报错")


def test_retrieval_rejects_an_unknown_mode() -> None:
    try:
        RetrievalProfile(mode="E9")
    except ValueError:
        pass
    else:
        raise AssertionError("未知 mode 应该报错")


def test_retrieval_rejects_an_unknown_fusion() -> None:
    try:
        RetrievalProfile(mode="E0", fusion="magic")
    except ValueError:
        pass
    else:
        raise AssertionError("未知 fusion 应该报错")


def test_the_retrieved_chunk_names_the_document_it_came_from() -> None:
    """检索结果必须带着 doc_id —— 没有来源就没法引用。"""
    profile = RetrievalProfile(mode="E0")
    hits = hybrid_retrieve("病假材料", [_chunk("leave-1", "病假需要材料。")], profile, k=5)
    assert hits
    assert all(h.doc_id == "leave-1" for h in hits)
    assert all(h.chunk_id for h in hits)


def test_the_profile_id_is_canonical_and_does_not_change_with_parameters() -> None:
    """profile_id 是**契约** —— 它不能跟着调参变。

    否则评测报告里「这次跑的是哪个配置」就无从回答。
    """
    a = RetrievalProfile(mode="E0")
    b = RetrievalProfile(mode="E0", bm25_k1=1.2, bm25_b=0.5, rrf_k=10)
    assert a.profile_id == b.profile_id


def test_the_result_profile_id_names_the_stacking() -> None:
    """结果里的 profile 标签要说清用了哪几层。"""
    label = result_profile_id("E3", "openai-compatible/bge-m3", "lexical-overlap")
    assert "E3" in label
    assert "bge-m3" in label


def test_the_chunking_keeps_the_source_document_linked() -> None:
    """切出来的块必须还认得自己属于哪份文档。"""
    doc = _doc("leave-1", ("CN-ALL",), "第一段。\n\n第二段。\n")
    chunks = chunk_document(doc, max_chars=20)
    assert chunks
    assert all(c.doc_id == "leave-1" for c in chunks)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
