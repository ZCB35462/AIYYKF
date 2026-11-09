"""M2-O02：Markdown 文档生命周期（候选→验证→发布→废止，原子索引）。

关键口径（计划 23 Task O02 / Review Focus #2）：
- 候选发布前不生效（活动库/索引不动）；发布 = 活动快照 + 索引**成套**切换；
- 索引/切块失败保持旧快照，**不清空全库**；发布/废止原子；
- 废止后新问答不再引用（历史记录保留，按当前授权另行处理）；
- 版本/指纹可查；并发发布按修订号冲突。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.core.identity import AccessDenied, Identity
from aiyykf.knowledge.answer import answer_policy_question
from aiyykf.knowledge.corpus import load_corpus
from aiyykf.knowledge.publication import (
    PublicationConflict,
    PublicationError,
    PublicationStore,
)

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"

DOC_ID = "POL-NEW-900"
META = {
    "doc_id": DOC_ID,
    "version": "1.0",
    "title": "电子发票验真与归档规定",
    "category": "expense",
    "status": "effective",
    "effective_range": "2020-01-01/2099-12-31",
    "applicability_event": "报销申请提交日",
    "read_scopes": ["employee", "finance"],
}
BODY = (
    "\n# 电子发票验真与归档\n\n"
    "电子发票报销前必须验真，验真截图随单归档。\n"
    "未验真的电子发票不得入账，财务复核时抽查。\n"
)
QUESTION = "电子发票报销前要验真吗？"


def _identity(caps: set[str]) -> Identity:
    return Identity(
        user_id="content_editor",
        capabilities=frozenset(caps),
        data_scopes=frozenset({"CN-ALL"}),
    )


MAINTAINER = _identity({"edit_documents", "publish_config"})


def _store(tmp_path: Path) -> PublicationStore:
    return PublicationStore(
        db_path=tmp_path / "publication.sqlite",
        active_dir=tmp_path / "active-corpus",
    )


# ---------------------------------------------------------------------------
# 导入与验证：权限、元数据、生效区间
# ---------------------------------------------------------------------------


def test_import_requires_edit_documents_capability(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with pytest.raises(AccessDenied):
        store.create_document_candidate(
            BODY, dict(META), identity=_identity({"run_analysis"})
        )


def test_incomplete_metadata_is_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    bad = dict(META)
    bad.pop("effective_range")
    with pytest.raises(PublicationError) as exc:
        store.create_document_candidate(BODY, bad, identity=MAINTAINER)
    assert exc.value.code == "INVALID_METADATA"


def test_overlapping_effective_range_blocks_validation(tmp_path: Path) -> None:
    store = _store(tmp_path)
    cid1 = store.create_document_candidate(BODY, dict(META), identity=MAINTAINER)
    assert store.validate_candidate(cid1, reviewer="审核人")["ok"] is True
    store.publish_candidate(
        cid1, identity=MAINTAINER, expected_revision=0, base_dir=CORPUS_DIR
    )
    # 同一 doc 的新版本生效区间与已发布版重叠 → 冲突阻断
    meta2 = dict(META, version="2.0")
    cid2 = store.create_document_candidate(BODY, meta2, identity=MAINTAINER)
    report = store.validate_candidate(cid2, reviewer="审核人")
    assert report["ok"] is False
    assert any("生效区间冲突" in b for b in report["blocking"]), report


# ---------------------------------------------------------------------------
# 发布前后：不生效 / 下一请求可见 / 原子切换
# ---------------------------------------------------------------------------


def test_candidate_is_not_searchable_before_publish(tmp_path: Path) -> None:
    store = _store(tmp_path)
    cid = store.create_document_candidate(BODY, dict(META), identity=MAINTAINER)
    store.validate_candidate(cid, reviewer="审核人")
    # 活动快照未动：旧九类语料原样，搜不到候选
    assert not store.active_dir.exists() or DOC_ID not in {
        d.doc_id for d in load_corpus(store.active_dir)
    }
    out = answer_policy_question(QUESTION, CORPUS_DIR)
    assert all(c["doc_id"] != DOC_ID for c in out["citations"])


def test_published_document_is_visible_to_the_next_request(tmp_path: Path) -> None:
    store = _store(tmp_path)
    cid = store.create_document_candidate(BODY, dict(META), identity=MAINTAINER)
    store.validate_candidate(cid, reviewer="审核人")
    record = store.publish_candidate(
        cid, identity=MAINTAINER, expected_revision=0, base_dir=CORPUS_DIR
    )
    assert record["doc_id"] == DOC_ID and record["fingerprint"]
    # 发布 = 活动快照 + 索引成套切换：下一请求可见
    active_ids = {d.doc_id for d in load_corpus(store.active_dir)}
    assert DOC_ID in active_ids
    out = answer_policy_question(QUESTION, store.active_dir)
    assert any(c["doc_id"] == DOC_ID for c in out["citations"]), out["citations"]


def test_index_failure_keeps_the_old_snapshot_not_an_empty_library(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    cid1 = store.create_document_candidate(BODY, dict(META), identity=MAINTAINER)
    store.validate_candidate(cid1, reviewer="审核人")
    store.publish_candidate(
        cid1, identity=MAINTAINER, expected_revision=0, base_dir=CORPUS_DIR
    )
    before = {d.doc_id for d in load_corpus(store.active_dir)}
    before_revision = store.revision

    meta2 = dict(META, doc_id="POL-NEW-901", title="另一个制度", version="1.0")
    cid2 = store.create_document_candidate(BODY, meta2, identity=MAINTAINER)
    store.validate_candidate(cid2, reviewer="审核人")

    def broken_indexer(_doc):
        raise RuntimeError("索引服务不可用")

    with pytest.raises(PublicationError) as exc:
        store.publish_candidate(
            cid2,
            identity=MAINTAINER,
            expected_revision=before_revision,
            base_dir=CORPUS_DIR,
            indexer=broken_indexer,
        )
    assert exc.value.code == "INDEX_FAILED"
    # 旧快照原样保留 —— 不清空全库
    after = {d.doc_id for d in load_corpus(store.active_dir)}
    assert after == before
    assert store.revision == before_revision


# ---------------------------------------------------------------------------
# 废止：新问答不再引用；历史记录保留
# ---------------------------------------------------------------------------


def test_retired_version_is_not_cited_by_new_questions(tmp_path: Path) -> None:
    store = _store(tmp_path)
    cid = store.create_document_candidate(BODY, dict(META), identity=MAINTAINER)
    store.validate_candidate(cid, reviewer="审核人")
    store.publish_candidate(
        cid, identity=MAINTAINER, expected_revision=0, base_dir=CORPUS_DIR
    )
    assert any(
        c["doc_id"] == DOC_ID
        for c in answer_policy_question(QUESTION, store.active_dir)["citations"]
    )

    store.retire_version(DOC_ID, "1.0", identity=MAINTAINER)
    out = answer_policy_question(QUESTION, store.active_dir)
    assert all(c["doc_id"] != DOC_ID for c in out["citations"]), (
        "废止后新问答不得再引用"
    )
    # 历史仍可查（不删除记录；历史读取按当前授权另行处理）
    record = store.doc_record(DOC_ID)
    assert record is not None and record["retired"] is True


# ---------------------------------------------------------------------------
# 版本/指纹可查、并发发布冲突
# ---------------------------------------------------------------------------


def test_version_and_fingerprint_are_queryable(tmp_path: Path) -> None:
    store = _store(tmp_path)
    cid = store.create_document_candidate(BODY, dict(META), identity=MAINTAINER)
    validated = store.validate_candidate(cid, reviewer="审核人")
    store.publish_candidate(
        cid, identity=MAINTAINER, expected_revision=0, base_dir=CORPUS_DIR
    )
    record = store.doc_record(DOC_ID)
    assert record is not None
    assert record["version"] == "1.0"
    assert record["content_hash"] and record["fingerprint"]
    assert record["fingerprint"] == validated["fingerprint"]
    assert record["reviewer"] == "审核人"
    status = store.snapshot_status()
    assert status["index_hash"], "索引指纹必须可查"
    assert DOC_ID in {d["doc_id"] for d in status["docs"]}


def test_concurrent_publish_conflicts_on_revision(tmp_path: Path) -> None:
    store = _store(tmp_path)
    cid1 = store.create_document_candidate(BODY, dict(META), identity=MAINTAINER)
    store.validate_candidate(cid1, reviewer="审核人")
    cid2 = store.create_document_candidate(
        BODY, dict(META, doc_id="POL-NEW-902", title="再一个制度"), identity=MAINTAINER
    )
    store.validate_candidate(cid2, reviewer="审核人")

    store.publish_candidate(
        cid1, identity=MAINTAINER, expected_revision=0, base_dir=CORPUS_DIR
    )
    # 第二个发布者仍拿旧修订号 → 冲突，不覆盖对方
    with pytest.raises(PublicationConflict):
        store.publish_candidate(
            cid2, identity=MAINTAINER, expected_revision=0, base_dir=CORPUS_DIR
        )
    # 拿到新修订号后可发布
    store.publish_candidate(
        cid2, identity=MAINTAINER, expected_revision=1, base_dir=CORPUS_DIR
    )
