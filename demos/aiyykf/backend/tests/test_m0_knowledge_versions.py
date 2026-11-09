"""M0-K02 稳定文档/版本身份与历史引用回放（计划 14 Task K02）。

覆盖：
- 同一文档两个版本不冲突（稳定 document_id + 独立 version_id）；
- 生效日期交叠给明确异常（同文档）；不同文档交叠仍是并列冲突（可见不隐藏）；
- 撤下版本的历史引用需旧版阅读权限；
- legacy alias 解析（version_id / doc+version / 裸 doc_id / 带块号旧引用）；
- 历史/索引/反馈/cache 依赖版本一起记录，缺依赖不可回放。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from aiyykf.knowledge.answer import answer_policy_question
from aiyykf.knowledge.corpus import CorpusError, DocumentMeta, load_corpus, version_id_for
from aiyykf.knowledge.versions import (
    VersionError,
    VersionOverlapError,
    ensure_disjoint_versions,
    replayable_version_ref,
    resolve_applicable,
    resolve_version_ref,
    version_identity,
)

CATEGORIES = (
    "company",
    "leave",
    "attendance",
    "expense",
    "procurement",
    "warehouse",
    "sales",
    "aftersales",
    "data",
)


def _doc(
    doc_id: str,
    version: str,
    *,
    category: str = "leave",
    status: str = "effective",
    effective_range: str = "2026-01-01/2026-12-31",
    applicability_event: str = "请假申请提交日",
    read_scopes: tuple[str, ...] = ("employee",),
    body: str = "\n# 条款\n\n年假额度按司龄核定。\n",
) -> DocumentMeta:
    return DocumentMeta(
        doc_id=doc_id,
        version=version,
        title=f"测试制度-{doc_id}",
        category=category,
        status=status,
        effective_range=effective_range,
        applicability_event=applicability_event,
        read_scopes=read_scopes,
        content_hash="0" * 64,
        source_path=f"<memory:{doc_id}@{version}>",
        body=body,
    )


def _write_corpus(root: Path, docs: list[DocumentMeta]) -> Path:
    """按 (doc_id, version) 落文件 —— 文件名带序号与版本，同文档多版本不互相覆盖。"""
    root.mkdir(parents=True, exist_ok=True)
    present = {d.category for d in docs}
    stubs = [
        _doc(
            f"POL-STUB-{c.upper()}",
            "1.0",
            category=c,
            applicability_event="测试事件",
            body=f"\n# {c} stub\n\n占位条款。\n",
        )
        for c in CATEGORIES
        if c not in present
    ]
    for i, d in enumerate((*docs, *stubs)):
        lines = [
            "---",
            f"doc_id: {d.doc_id}",
            f'version: "{d.version}"',
            f"title: {d.title}",
            f"category: {d.category}",
            f"status: {d.status}",
            f"effective_range: {d.effective_range}",
            f"applicability_event: {d.applicability_event}",
            "read_scopes:",
        ]
        lines.extend(f"  - {s}" for s in d.read_scopes)
        lines.append("---")
        (root / f"{i:02d}-{d.doc_id}~{d.version}.md").write_text(
            "\n".join(lines) + d.body, encoding="utf-8"
        )
    return root


def _ctx(*doc_scopes: str):
    return SimpleNamespace(identity=SimpleNamespace(doc_scopes=frozenset(doc_scopes)))


# ---------- 同一文档两个版本不冲突 ----------


def test_same_document_two_versions_do_not_conflict(tmp_path: Path) -> None:
    root = _write_corpus(
        tmp_path / "corpus",
        [
            _doc(
                "POL-MVER-001",
                "1.0",
                effective_range="2025-01-01/2025-12-31",
                body="\n# v1.0\n\n满 3 年不满 5 年给 5 天。\n",
            ),
            _doc(
                "POL-MVER-001",
                "2.0",
                effective_range="2026-01-01/2026-12-31",
                body="\n# v2.0\n\n满 3 年不满 5 年给 6 天。\n",
            ),
        ],
    )
    docs = load_corpus(root)
    versions = [d for d in docs if d.doc_id == "POL-MVER-001"]
    assert {d.version for d in versions} == {"1.0", "2.0"}

    # 独立 version_id：稳定、唯一、不互相覆盖
    ids = {version_identity(d) for d in versions}
    assert ids == {"POL-MVER-001@1.0", "POL-MVER-001@2.0"}
    again = {
        version_identity(d) for d in load_corpus(root) if d.doc_id == "POL-MVER-001"
    }
    assert again == ids

    # 双闭生效期各归其版（含边界日）
    def _at(day: str) -> set[str]:
        return {
            version_identity(v.doc)
            for v in resolve_applicable(docs, day, "请假申请提交日")
            if v.doc.doc_id == "POL-MVER-001"
        }

    assert _at("2025-12-31") == {"POL-MVER-001@1.0"}
    assert _at("2026-01-01") == {"POL-MVER-001@2.0"}
    assert _at("2025-06-01") == {"POL-MVER-001@1.0"}


def test_two_versions_keep_their_own_citations_and_dependencies(
    tmp_path: Path,
) -> None:
    """同一文档两版不串版：引用/依赖按 as_of 各归其版。"""
    root = _write_corpus(
        tmp_path / "corpus",
        [
            _doc(
                "POL-MVER-001",
                "1.0",
                effective_range="2025-01-01/2025-12-31",
                body="\n# v1.0\n\n满 3 年不满 5 年给 5 天。\n",
            ),
            _doc(
                "POL-MVER-001",
                "2.0",
                effective_range="2026-01-01/2026-12-31",
                body="\n# v2.0\n\n满 3 年不满 5 年给 6 天。\n",
            ),
        ],
    )
    r1 = answer_policy_question(
        "满 3 年不满 5 年给多少天？", root, as_of="2025-06-01"
    )
    r2 = answer_policy_question(
        "满 3 年不满 5 年给多少天？", root, as_of="2026-06-01"
    )
    for res, expect in ((r1, "POL-MVER-001@1.0"), (r2, "POL-MVER-001@2.0")):
        cited = [c for c in res["citations"] if c["doc_id"] == "POL-MVER-001"]
        assert cited, res["citations"]
        assert {c["version_id"] for c in cited} == {expect}
        other = "POL-MVER-001@2.0" if expect.endswith("1.0") else "POL-MVER-001@1.0"
        assert other not in {c["version_id"] for c in res["citations"]}
        # 依赖版本一起记录（历史/索引/反馈/cache 复用同一 key）
        deps = [d for d in res["dependencies"] if d["doc_id"] == "POL-MVER-001"]
        assert deps and all(d["version_id"] == expect for d in deps)
        assert all(d["content_hash"] for d in deps)


# ---------- 生效日期交叠给明确异常 ----------


def test_overlapping_effective_dates_give_explicit_error(tmp_path: Path) -> None:
    root = _write_corpus(
        tmp_path / "corpus",
        [
            _doc("POL-MVER-002", "1.0", effective_range="2026-01-01/2026-06-30"),
            _doc("POL-MVER-002", "2.0", effective_range="2026-04-01/2026-12-31"),
        ],
    )
    with pytest.raises(VersionOverlapError) as exc:
        load_corpus(root)
    assert isinstance(exc.value, VersionError)
    msg = str(exc.value)
    assert "POL-MVER-002" in msg
    assert "1.0" in msg and "2.0" in msg


def test_overlapping_effective_dates_touching_endpoints_still_conflict() -> None:
    """双闭生效期：共用边界日 = 同一天两版都生效，就是交叠。"""
    docs = [
        _doc("POL-MVER-002", "1.0", effective_range="2026-01-01/2026-03-31"),
        _doc("POL-MVER-002", "2.0", effective_range="2026-03-31/2026-12-31"),
    ]
    with pytest.raises(VersionOverlapError):
        ensure_disjoint_versions(docs)


def test_overlapping_different_documents_stay_visible_not_rejected(
    tmp_path: Path,
) -> None:
    """不同文档的生效期交叠是并列冲突 —— 仍然「展示不隐藏」，不是装载异常。"""
    root = _write_corpus(
        tmp_path / "corpus",
        [
            _doc("POL-MDIF-001", "1.0", effective_range="2026-01-01/2026-06-30"),
            _doc("POL-MDIF-002", "1.0", effective_range="2026-04-01/2026-12-31"),
        ],
    )
    docs = load_corpus(root)
    got = resolve_applicable(docs, "2026-05-01", "请假申请提交日")
    ids = {v.doc.doc_id for v in got}
    assert {"POL-MDIF-001", "POL-MDIF-002"} <= ids


def test_same_document_same_version_twice_is_rejected(tmp_path: Path) -> None:
    root = _write_corpus(
        tmp_path / "corpus",
        [
            _doc("POL-MVER-001", "1.0"),
            _doc("POL-MVER-001", "1.0", body="\n# 条款\n\n另一份正文。\n"),
        ],
    )
    with pytest.raises(CorpusError):
        load_corpus(root)


# ---------- legacy alias 解析 ----------


def test_legacy_alias_resolution() -> None:
    docs = [
        _doc("POL-ALIAS-001", "1.0", effective_range="2025-01-01/2025-12-31"),
        _doc("POL-ALIAS-001", "2.0", effective_range="2026-01-01/2026-12-31"),
        _doc("POL-ALIAS-002", "1.0"),
    ]
    # 新式 version_id
    assert resolve_version_ref("POL-ALIAS-001@2.0", docs).version == "2.0"
    assert resolve_version_ref("POL-ALIAS-002@1.0", docs).version == "1.0"
    # 带块号的历史引用同样解析到版本
    assert resolve_version_ref("POL-ALIAS-001@1.0#3", docs).version == "1.0"
    # legacy：doc_id + version
    assert resolve_version_ref("POL-ALIAS-001", docs, version="1.0").version == "1.0"
    # legacy：单一版本的裸 doc_id 唯一解析
    assert resolve_version_ref("POL-ALIAS-002", docs).version == "1.0"
    # 缺依赖：多版本裸 doc_id 不可判定 → 拒绝，不猜版本
    assert resolve_version_ref("POL-ALIAS-001", docs) is None
    # 未知/残缺引用 → 拒绝
    assert resolve_version_ref("POL-NOPE-001", docs) is None
    assert resolve_version_ref("POL-ALIAS-001@9.9", docs) is None


def test_version_identity_is_stable_and_prefixed_by_document() -> None:
    assert version_id_for("POL-A", "1.0") == "POL-A@1.0"
    doc = _doc("POL-A", "1.0")  # 未填 version_id 的旧构造路径
    assert version_identity(doc) == "POL-A@1.0"


# ---------- 撤下版本的历史引用需旧版阅读权限 ----------


def test_withdrawn_version_history_ref_requires_old_version_read_permission(
    tmp_path: Path,
) -> None:
    root = _write_corpus(
        tmp_path / "corpus",
        [
            _doc(
                "POL-MVER-003",
                "1.0",
                effective_range="2025-01-01/2025-12-31",
                status="superseded",
                read_scopes=("hr",),
            ),
            _doc(
                "POL-MVER-003",
                "2.0",
                effective_range="2026-01-01/2026-12-31",
                status="effective",
                read_scopes=("employee",),
            ),
        ],
    )
    docs = load_corpus(root)
    # 撤下版本不在当前生效集合 —— 它只能作为历史引用存在
    today = {
        version_identity(v.doc)
        for v in resolve_applicable(docs, "2026-06-01", "请假申请提交日")
        if v.doc.doc_id == "POL-MVER-003"
    }
    assert today == {"POL-MVER-003@2.0"}

    old_ref = "POL-MVER-003@1.0"
    # 有旧版阅读权限（hr）→ 可回放
    old = replayable_version_ref(old_ref, docs, _ctx("hr"))
    assert old is not None
    assert version_identity(old) == old_ref
    # 只有现行版权限（employee）→ 不可回放，旧版内容不泄露
    assert replayable_version_ref(old_ref, docs, _ctx("employee")) is None
    # 无主体 / 空权限 → 拒绝
    assert replayable_version_ref(old_ref, docs, None) is None
    assert replayable_version_ref(old_ref, docs, _ctx()) is None
    # 显式全库授权可回放旧版
    assert replayable_version_ref(old_ref, docs, _ctx("*")) is not None
    # 现行版本用其自身阅读权限即可回放
    assert replayable_version_ref("POL-MVER-003@2.0", docs, _ctx("employee")) is not None


def test_missing_version_dependency_cannot_replay(tmp_path: Path) -> None:
    """缺依赖不可回放：版本缺失/未知引用一律拒绝，不回落到别的版本。"""
    root = _write_corpus(
        tmp_path / "corpus",
        [
            _doc(
                "POL-MVER-001",
                "1.0",
                effective_range="2025-01-01/2025-12-31",
                body="\n# v1.0\n\n满 3 年不满 5 年给 5 天。\n",
            ),
            _doc(
                "POL-MVER-001",
                "2.0",
                effective_range="2026-01-01/2026-12-31",
                body="\n# v2.0\n\n满 3 年不满 5 年给 6 天。\n",
            ),
        ],
    )
    docs = load_corpus(root)
    ctx = _ctx("employee")
    assert replayable_version_ref("POL-MVER-001@9.9", docs, ctx) is None
    assert replayable_version_ref("POL-MVER-001", docs, ctx) is None  # 多版本裸引用

    # 回答记下的依赖版本可以精确回放……
    res = answer_policy_question(
        "满 3 年不满 5 年给多少天？", root, as_of="2026-06-01"
    )
    deps = [d for d in res["dependencies"] if d["doc_id"] == "POL-MVER-001"]
    assert deps
    ref = deps[0]["version_id"]
    assert replayable_version_ref(ref, docs, ctx) is not None

    # ……该版本从语料消失后（依赖缺失）不可回放
    remaining = [d for d in docs if version_identity(d) != ref]
    assert replayable_version_ref(ref, remaining, ctx) is None
