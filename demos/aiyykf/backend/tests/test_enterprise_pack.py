"""P3-A 企业知识包接入：包二选一、词表扩展、默认不变、重鉴权不泄漏。

覆盖（task-51 步骤 4）：
  * 企业包 100 篇 0 解析失败、12 类计数正确、read_scopes 全在词表且无 *；
  * 空 doc_scopes 仍默认拒绝（K01 不变）；
  * AIYYKF_CORPUS_PACK 未设置时默认包一个字节不变；
  * 切 enterprise-demo 后检索可用；未知包名/目录缺失明确报错；
  * 两包绝不合并（同主题冲突版本不并存）；
  * 历史/缓存复用下重鉴权不泄漏（受限身份看不到 tech/legal/security）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.core.assets import resolve_asset_dir
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.knowledge.answer import answer_policy_question
from aiyykf.knowledge.corpus import (
    READ_SCOPE_VOCABULARY,
    CorpusError,
    allowed_documents,
    enterprise_demo_dir,
    load_corpus,
    resolve_corpus_dir,
)
from aiyykf.knowledge.pipeline import PROFILE_E0, hybrid_retrieve


def _ctx(doc_scopes: set[str], user_id: str = "u-p3a") -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id=user_id,
            capabilities=frozenset({"ask_documents"}),
            data_scopes=frozenset(),
            doc_scopes=frozenset(doc_scopes),
        ),
        release_id=None,
        trace_id="t-p3a",
        budget=Budget(),
    )


def test_enterprise_pack_loads_100_docs_zero_failures() -> None:
    docs = load_corpus(enterprise_demo_dir())
    assert len(docs) == 100
    cats = {d.category for d in docs}
    assert len(cats) == 12
    counts: dict = {}
    for d in docs:
        counts[d.category] = counts.get(d.category, 0) + 1
    assert sum(counts.values()) == 100
    assert sorted(counts.values()) == [4, 5, 5, 6, 8, 8, 8, 10, 10, 12, 12, 12]


def test_enterprise_read_scopes_within_vocabulary_and_no_star() -> None:
    docs = load_corpus(enterprise_demo_dir())
    for d in docs:
        assert d.read_scopes, f"{d.doc_id} 必须声明 read_scopes"
        assert "*" not in d.read_scopes, f"{d.doc_id} 禁止 *"
        assert set(d.read_scopes) <= READ_SCOPE_VOCABULARY, d.doc_id
    used = {s for d in docs for s in d.read_scopes}
    assert {"tech", "legal", "security"} <= used, "新 scope 应实际被企业包使用"


def test_empty_doc_scopes_still_denied() -> None:
    docs = load_corpus(enterprise_demo_dir())
    assert allowed_documents(_ctx(set()), docs) == []
    assert allowed_documents(None, docs) == []


def test_default_pack_unchanged_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AIYYKF_CORPUS_PACK", raising=False)
    assert resolve_corpus_dir() == resolve_asset_dir("reviewed-corpus")
    docs = load_corpus(resolve_corpus_dir())
    # 默认包仍是复核语料（POL-* 体系），不是企业包
    assert all(d.doc_id.startswith("POL-") for d in docs)


def test_switch_to_enterprise_pack_retrieves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "enterprise-demo")
    target = resolve_corpus_dir()
    assert target == enterprise_demo_dir()
    result = answer_policy_question(
        "补卡申请须填写哪些内容？",
        target,
        _ctx({"hr", "manager", "employee"}),
    )
    cited = {c.get("doc_id") for c in result.get("citations") or []}
    assert cited, "切换后检索必须有引用"
    assert cited <= {d.doc_id for d in load_corpus(target)}, "引用必须来自企业包"


def test_unknown_pack_name_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "nonsense-pack")
    with pytest.raises(CorpusError):
        resolve_corpus_dir()


def test_missing_pack_dir_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AIYYKF_ASSETS_DIR", str(tmp_path))
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "enterprise-demo")
    with pytest.raises(CorpusError):
        resolve_corpus_dir()


def test_two_packs_never_merge(monkeypatch: pytest.MonkeyPatch) -> None:
    old = load_corpus(resolve_asset_dir("reviewed-corpus"))
    new = load_corpus(enterprise_demo_dir())
    old_ids = {d.doc_id for d in old}
    new_ids = {d.doc_id for d in new}
    assert not (old_ids & new_ids), "两包 doc_id 必须互斥"
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "enterprise-demo")
    one = load_corpus(resolve_corpus_dir())
    assert {d.doc_id for d in one} == new_ids  # 二选一，不是并集
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "reviewed-corpus")
    other = load_corpus(resolve_corpus_dir())
    assert {d.doc_id for d in other} == old_ids


def test_reauth_on_cached_chunks_does_not_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    """历史/缓存复用同一批 chunks 时，重鉴权按身份过滤（K01 同一出口）。"""
    monkeypatch.setenv("AIYYKF_CORPUS_PACK", "enterprise-demo")
    target = resolve_corpus_dir()
    # 先以宽身份提问（进程内 chunk 缓存被填充）
    wide = answer_policy_question("补卡申请须填写哪些内容？", target, _ctx({"hr", "manager"}))
    assert any(c.get("doc_id") == "ZSK-HR-002" for c in wide.get("citations") or [])
    # 再以受限身份（仅 employee）提问同一目录 —— hr 级文档不得泄漏
    narrow = answer_policy_question("补卡申请须填写哪些内容？", target, _ctx({"employee"}))
    narrow_docs = {c.get("doc_id") for c in narrow.get("citations") or []}
    docs = {d.doc_id: d for d in load_corpus(target)}
    for doc_id in narrow_docs:
        assert doc_id in docs
        # 重鉴权语义：引用必须对窄身份**可读**（scope 有交集）。
        # employee+hr 双 scope 的文档（如 ZSK-ONB-099）对 employee 可读，
        # 不是泄漏；纯 hr/manager 文档才是。
        assert set(docs[doc_id].read_scopes) & {"employee"}, f"{doc_id} 泄漏给 employee-only 身份"
    assert "ZSK-HR-002" not in narrow_docs, "纯 hr 文档不得出现在 employee 身份的引用里"
