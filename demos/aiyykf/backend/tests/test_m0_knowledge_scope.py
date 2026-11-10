"""M0-K01：文档权限默认拒绝与显式授权迁移（空范围=拒绝，显式 * 才是全库）。

安全需求（计划 14 Global Constraints / Review Focus 1）：
文档缺 scope 默认拒绝，仅显式全库授权可读全库；空 doc_scopes 在旧实现里
被当成「内部调用，不做过滤」—— 任何未授权账号都能读全部制度正文。
本文件用独立拒绝测试钉住新语义，作为 tests/test_retrieval_scope.py
两条旧期望（『空 scope 看全库』『无上下文不过滤』）改断言的依据。

五个场景（每条独立建库/建身份，互不共享状态）：
(a) 空范围 —— 默认拒绝；(b) 显式 * —— 全库；(c) 单文档范围 —— 只见自己的；
(d) 撤权后缓存/引用原文 —— 重新鉴权，旧命中不许把原文带回来；
(e) 已存在但无权文档 —— 标题/存在性零暴露。
外加：read_scopes 词表与演示账号映射的冻结记录、演示授权一次性迁移。
"""

from __future__ import annotations

import json
from pathlib import Path

from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import (
    DEMO_DOC_SCOPES,
    DOC_GRANT_MIGRATION_KEY,
    AccountStore,
    Identity,
)
from aiyykf.core.settings import Budget
from aiyykf.knowledge.answer import _visible_docs, answer_policy_question
from aiyykf.knowledge.corpus import (
    READ_SCOPE_VOCABULARY,
    allowed_documents,
    load_corpus,
)

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"

# ---------------------------------------------------------------------------
# 冻结记录：词表与演示账号映射。变化必须显式改这里 —— 不许顺手扩权。
# ---------------------------------------------------------------------------

# P3-A（2026-11-10）冻结记录更新，改写理由（断言保留，语义显式改写）：
# * 词表扩 tech/legal/security —— 企业包（assets/enterprise-demo）的工程/法务/
#   安全文档需要与 employee 全员层分离的可读范围（reports/enterprise-p0/
#   doc-permissions.md 评审结论）。冻结记录是「显式改」而非「顺手扩」。
# * 演示账号原 `*` 改为九词显式枚举（P3-A 红线：禁止 *）。广度不变：
#   `*` 与全词表枚举在 allowed_documents 等价（无 read_scopes 的文档两者都
#   不可读），枚举可审计且未知 scope fail-closed。
FROZEN_READ_SCOPES = frozenset(
    {
        "employee", "manager", "hr", "ops", "finance", "warehouse",
        "tech", "legal", "security",
    }
)
#: reviewed-corpus 实际使用的 scope 子集（历史 6 词）——企业包新词不得渗入
#: 旧语料，旧语料也不得漂移出新词。
FROZEN_USED_SCOPES = frozenset(
    {"employee", "manager", "hr", "ops", "finance", "warehouse"}
)
# H1-A（2026-11-10）冻结记录更新，改写理由：新增统一演示账号 demo ——
# 九词显式枚举（禁 *，与 P3-A 红线一致）；旧账号保留为测试夹具，映射不变。
FROZEN_DEMO_DOC_SCOPES = {
    "demo": frozenset(
        {"employee", "manager", "hr", "ops", "finance", "warehouse", "tech", "legal", "security"}
    ),
    "ops_east": frozenset({"employee", "ops"}),
    "ops_west": frozenset({"employee", "ops"}),
    "content_editor": frozenset(
        {"employee", "manager", "hr", "ops", "finance", "warehouse", "tech", "legal", "security"}
    ),
    "technical_reviewer": frozenset(
        {"employee", "manager", "hr", "ops", "finance", "warehouse", "tech", "legal", "security"}
    ),
    "permission_admin": frozenset(
        {"employee", "manager", "hr", "ops", "finance", "warehouse", "tech", "legal", "security"}
    ),
}

LEAVE_QUESTION = "请病假连续两天需要什么材料？"
WAREHOUSE_QUESTION = "调拨单须包含哪些内容？"


def _ctx(doc_scopes: set[str] | frozenset[str], user_id: str = "u-k01") -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id=user_id,
            capabilities=frozenset({"ask_documents"}),
            data_scopes=frozenset(),
            doc_scopes=frozenset(doc_scopes),
        ),
        release_id=None,
        trace_id="t-m0-k01",
        budget=Budget(),
    )


# ---------------------------------------------------------------------------
# 词表 / 映射冻结（步骤 1）
# ---------------------------------------------------------------------------


def test_corpus_read_scopes_vocabulary_is_frozen() -> None:
    docs = load_corpus(CORPUS_DIR)
    used = {s for d in docs for s in d.read_scopes}
    # P3-A 改写理由（原断言 used == 词表整体，在 9 词下不可能成立——旧语料
    # 不使用新词，这正是期望行为）：拆成「使用集冻结」+「词表整体冻结」两半：
    # 旧语料的实际使用集必须仍是历史 6 词（防旧语料漂移/新词渗入），
    # 产品词表整体 == 9 词冻结记录（防顺手扩权）。
    assert used == FROZEN_USED_SCOPES, "reviewed-corpus 的 scope 使用集已漂移 —— 显式改冻结记录"
    assert READ_SCOPE_VOCABULARY == FROZEN_READ_SCOPES
    assert FROZEN_USED_SCOPES <= READ_SCOPE_VOCABULARY
    for d in docs:
        assert d.read_scopes, f"{d.doc_id} 必须声明 read_scopes（缺 scope 默认拒绝）"
        assert set(d.read_scopes) <= READ_SCOPE_VOCABULARY


def test_demo_account_doc_grants_mapping_is_frozen(tmp_path: Path) -> None:
    assert DEMO_DOC_SCOPES == FROZEN_DEMO_DOC_SCOPES, "演示账号映射已漂移 —— 显式改冻结记录"

    # 不静默失权：显式映射在**当前语料**上对每个演示账号都覆盖全部文档
    docs = load_corpus(CORPUS_DIR)
    for user_id, scopes in FROZEN_DEMO_DOC_SCOPES.items():
        readable = allowed_documents(_ctx(scopes, user_id=user_id), docs)
        assert {d.doc_id for d in readable} == {d.doc_id for d in docs}, (
            f"{user_id} 在迁移后失去了文档权限"
        )

    # seed 出来的账号就是这份显式映射（不再依赖「空范围=全库」）
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    for user_id, scopes in FROZEN_DEMO_DOC_SCOPES.items():
        ident = store._load_identity(user_id)
        assert ident is not None and ident.doc_scopes == scopes, user_id


# ---------------------------------------------------------------------------
# (a) 空范围 —— 默认拒绝
# ---------------------------------------------------------------------------


def test_empty_doc_scopes_is_denied_by_default() -> None:
    docs = load_corpus(CORPUS_DIR)
    empty = _ctx(set())
    # 服务端过滤：空范围 = 看不见任何文档（旧期望「看全库」作废）
    assert allowed_documents(empty, docs) == []
    assert _visible_docs(docs, empty) == []

    out = answer_policy_question(LEAVE_QUESTION, CORPUS_DIR, ctx=empty)
    assert out["mode"] != "answered", "无授权不能作答"
    assert out["citations"] == []
    assert out["retrieved"] == [], "先鉴权再检索 —— 无授权连检索都不该发生"
    assert out.get("refusal_reason") == "no_authorized_documents"
    blob = json.dumps(out, ensure_ascii=False)
    for d in docs:
        assert d.doc_id not in blob and d.title not in blob, "拒绝响应不得暴露任何文档"


def test_no_identity_caller_is_denied_by_the_canonical_filter() -> None:
    """无身份 = 无主体 = 无读取权（失败关闭）。

    这是 test_retrieval_scope.py 旧期望「无上下文不过滤」的独立拒绝测试依据：
    canonical 过滤器对无身份调用返回空；_visible_docs 的 None 语义只保留给
    无用户主体的内部调用（procedure/评测），对外路径永远带身份。
    """
    docs = load_corpus(CORPUS_DIR)
    assert allowed_documents(None, docs) == []


# ---------------------------------------------------------------------------
# (b) 显式 * —— 全库
# ---------------------------------------------------------------------------


def test_explicit_wildcard_scope_reads_the_full_corpus() -> None:
    docs = load_corpus(CORPUS_DIR)
    full = _ctx({"*"})
    assert {d.doc_id for d in allowed_documents(full, docs)} == {d.doc_id for d in docs}

    out = answer_policy_question(LEAVE_QUESTION, CORPUS_DIR, ctx=full)
    assert any(c["doc_id"] == "POL-LEAVE-002" for c in out["citations"]), out["citations"]


# ---------------------------------------------------------------------------
# (c) 单文档范围 —— 只见自己的
# ---------------------------------------------------------------------------


def test_single_scope_reads_only_its_own_documents() -> None:
    docs = load_corpus(CORPUS_DIR)
    wh_only = _ctx({"warehouse"})
    visible_ids = {d.doc_id for d in allowed_documents(wh_only, docs)}
    # warehouse 范围 = 仓储制度 + 采购制度（词表冻结下的精确集合）
    assert visible_ids == {"POL-WH-006", "POL-PROC-005"}, visible_ids

    out = answer_policy_question(WAREHOUSE_QUESTION, CORPUS_DIR, ctx=wh_only)
    assert any(c["doc_id"] == "POL-WH-006" for c in out["citations"]), out["citations"]

    # 范围外的文档必须**不在结果里** —— 不是排在后面，是不存在
    out2 = answer_policy_question(LEAVE_QUESTION, CORPUS_DIR, ctx=wh_only)
    blob = json.dumps(out2, ensure_ascii=False)
    assert "POL-LEAVE-002" not in blob
    for c in out2["citations"]:
        assert c["doc_id"] in visible_ids
    for r in out2["retrieved"]:
        assert r["doc_id"] in visible_ids


# ---------------------------------------------------------------------------
# (d) 撤权后缓存/引用原文 —— 重新鉴权，缓存不许把原文带回来
# ---------------------------------------------------------------------------


def test_revocation_reauthorizes_and_returns_no_cached_original_text(
    monkeypatch,
) -> None:
    import aiyykf.knowledge.answer as answer_mod

    real_retrieve = answer_mod.hybrid_retrieve
    captured: dict = {}

    def _capturing(*args, **kwargs):
        hits = real_retrieve(*args, **kwargs)
        captured["hits"] = hits
        return hits

    monkeypatch.setattr(answer_mod, "hybrid_retrieve", _capturing)
    before = answer_policy_question(
        LEAVE_QUESTION, CORPUS_DIR, ctx=_ctx({"employee", "hr"})
    )
    assert before["citations"], "前置：撤权前读得到病假制度（引用含原文摘录）"
    stale_hits = captured["hits"]
    assert any(h.doc_id == "POL-LEAVE-002" for h in stale_hits)

    # 撤权：文档范围收窄为 {"ops"}（病假制度对它不可读）。
    # 检索层模拟「撤权前建好的缓存」把旧命中原样返回 ——
    # 响应必须重新鉴权，缓存里的原文一个字都不许出库。
    monkeypatch.setattr(answer_mod, "hybrid_retrieve", lambda *a, **k: stale_hits)
    after = answer_policy_question(LEAVE_QUESTION, CORPUS_DIR, ctx=_ctx({"ops"}))
    blob = json.dumps(after, ensure_ascii=False)
    assert "POL-LEAVE-002" not in blob, "撤权后缓存把无权文档带了回来"
    for h in stale_hits:
        if h.doc_id == "POL-LEAVE-002":
            assert h.text[:20] not in blob, "撤权后引用原文泄漏"
    for c in after["citations"]:
        assert c["doc_id"] != "POL-LEAVE-002"


# ---------------------------------------------------------------------------
# (e) 已存在但无权文档 —— 标题/存在性零暴露
# ---------------------------------------------------------------------------


def test_existing_but_unauthorized_document_is_not_revealed() -> None:
    docs = load_corpus(CORPUS_DIR)
    wh = next(d for d in docs if d.doc_id == "POL-WH-006")

    # 前置对照：这份文档**确实存在**，对有授权的人是可答的
    entitled = answer_policy_question(WAREHOUSE_QUESTION, CORPUS_DIR, ctx=_ctx({"*"}))
    assert any(c["doc_id"] == wh.doc_id for c in entitled["citations"])

    # {"hr"} 无仓储范围：既不能引用它，也不能暴露它的标题/存在性
    out = answer_policy_question(WAREHOUSE_QUESTION, CORPUS_DIR, ctx=_ctx({"hr"}))
    blob = json.dumps(out, ensure_ascii=False)
    assert wh.doc_id not in blob
    assert wh.title not in blob
    for c in out["citations"]:
        assert c["doc_id"] != wh.doc_id
    for r in out["retrieved"]:
        assert r["doc_id"] != wh.doc_id
    assert out["mode"] != "answered" or all(
        c["doc_id"] != wh.doc_id for c in out["citations"]
    )


# ---------------------------------------------------------------------------
# 演示账号显式授权迁移（一次性，记录旧/新 grant_revision）
# ---------------------------------------------------------------------------


def _legacy_store(tmp_path: Path) -> AccountStore:
    """模拟 K01 之前的老 seed：四个演示账号 doc_scopes 为空（旧语义=全库）。"""
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    conn = store._require_conn()
    for user_id in (
        "ops_east",
        "ops_west",
        "technical_reviewer",
        "permission_admin",
        "content_editor",
    ):
        conn.execute(
            "INSERT INTO accounts(user_id,password_hash,capabilities,data_scopes,doc_scopes,grant_revision) "
            "VALUES (?,?,?,?,?,1)",
            (
                user_id,
                "scrypt$legacy$00",
                "run_analysis",
                "CN-EAST" if user_id == "ops_east" else "",
                # content_editor 老 seed 就是显式 *，不参与迁移
                "" if user_id != "content_editor" else "*",
            ),
        )
    conn.execute(
        "INSERT INTO threads(thread_id,user_id,workspace,title,question,answer,state) "
        "VALUES ('th-legacy','ops_east','knowledge','旧记录','问','答','answered')"
    )
    conn.commit()
    return store


def test_demo_grant_migration_records_old_and_new_grant_revision(
    tmp_path: Path,
) -> None:
    store = _legacy_store(tmp_path)
    store.seed_demo_accounts()  # 一次性显式授权迁移

    east = store._load_identity("ops_east")
    assert east is not None
    assert east.doc_scopes == frozenset({"employee", "ops"}), "旧演示账号迁移后仍为空范围"
    assert east.grant_revision == 2, "授权变更必须修订 grant_revision（旧 1 → 新 2）"
    # 只动 doc_scopes + grant_revision —— 不重置用户活动库
    assert east.data_scopes == frozenset({"CN-EAST"})

    conn = store._require_conn()
    row = conn.execute(
        "SELECT value FROM app_meta WHERE key=?", (DOC_GRANT_MIGRATION_KEY,)
    ).fetchone()
    assert row is not None, "迁移必须留下旧/新 grant_revision 记录"
    record = {e["user_id"]: e for e in json.loads(row[0])}
    assert record["ops_east"]["old_grant_revision"] == 1
    assert record["ops_east"]["new_grant_revision"] == 2
    assert record["ops_east"]["migrated"] is True

    # 已显式授权的账号不重复修订
    editor = store._load_identity("content_editor")
    assert editor.grant_revision == 1 and editor.doc_scopes == frozenset({"*"})

    # 用户活动库原样保留
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM threads WHERE thread_id='th-legacy'"
        ).fetchone()[0]
        == 1
    )

    # 一次性：重复 seed 不再修订、不改记录
    store.seed_demo_accounts()
    again = store._load_identity("ops_east")
    assert again.grant_revision == 2

    # 迁移不重开撤权：revoke 之后再 seed，空范围仍然是拒绝
    store.revoke_user_grants("ops_east")
    store.seed_demo_accounts()
    revoked = store._load_identity("ops_east")
    assert revoked.doc_scopes == frozenset()
    assert allowed_documents(_ctx(revoked.doc_scopes), load_corpus(CORPUS_DIR)) == []
