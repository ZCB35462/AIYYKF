"""T17 检索实验协议：保留集纪律的测试。

守四件事：

1. **开发集与保留集必须真的分开** —— 不是两个文件名，是事实不重叠
2. **默认必须先冻结** —— 开发集跑不满 8 组就不许冻结
3. **冻结之后不许改** —— 改了就报错，因为那次的成绩不是泛化证据
4. **保留集只跑冻结默认 + 登记过的对照** —— 没登记的 profile 一律拒绝

还有一个容易混的：**top-k 与 rrf_k 是两个参数**，
报告里的 `@N` 必须是实跑的那个 N，不能写死。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiyykf.improvement.retrieval_protocol import (
    MIN_DEV_GROUPS_BEFORE_FREEZE,
    ProtocolError,
    RetrievalProtocol,
    assert_disjoint_splits,
    canonical_case_payload,
    compute_case_hashes,
    freeze_default,
    load_frozen_default,
    load_holdout_hashes,
    load_protocol,
    load_raw_cases,
    suite_hash,
    verify_frozen,
    verify_holdout_hashes,
    write_holdout_hashes,
)

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


# --- 题库本身 ---


def test_the_shipped_splits_load() -> None:
    dev = load_raw_cases(EVAL_DIR / "rag_dev_cases.json")
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    assert len(dev["cases"]) == 36
    assert len(hold["cases"]) == 52
    # 保留集可答题必须都有块级标注
    answerable = [c for c in hold["cases"] if not c["expect_reject"]]
    assert answerable
    assert all(c["gold_chunks"] for c in answerable)


def test_the_holdout_anchors_carry_reviewed_source_intervals() -> None:
    """**每个金标准单位都带已审核源区间** —— 跨切块策略的稳定口径。"""
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    units = [
        g for c in hold["cases"] if not c["expect_reject"] for g in c["gold_chunks"]
    ]
    assert units
    for g in units:
        assert g.get("source_start") is not None, g
        assert g.get("source_end") is not None, g
        assert g["source_end"] > g["source_start"], g
        assert g.get("rationale"), g


def test_the_holdout_anchors_point_at_the_real_corpus_text() -> None:
    """**源区间必须真的指向语料里那一句** —— 否则锚点是假的。"""
    from aiyykf.core.assets import corpus_dir
    from aiyykf.knowledge.corpus import load_corpus

    bodies = {d.doc_id: d.body for d in load_corpus(corpus_dir())}
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    checked = 0
    for c in hold["cases"]:
        for g in c.get("gold_chunks", ()):
            body = bodies[g["doc_id"]]
            text = body[g["source_start"] : g["source_end"]]
            assert text.strip(), (c["case_id"], g)
            # 标注的关键词必须真的出现在锚定的那段原文里
            # （语料正文带 ** 强调标记，两边都要去掉再比）
            plain = text.replace("**", "")
            for kw in g.get("must_include", ()):
                assert kw.replace("**", "") in plain, (c["case_id"], kw, text[:80])
            checked += 1
    assert checked >= 50, checked


def test_the_dev_and_holdout_splits_are_disjoint() -> None:
    """**保留集必须是没见过的题** —— 三条独立检查。"""
    dev = load_raw_cases(EVAL_DIR / "rag_dev_cases.json")
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    assert_disjoint_splits(dev_cases=dev["cases"], holdout_cases=hold["cases"])


def test_a_reused_question_is_rejected() -> None:
    """把开发集的题抄进保留集 —— 必须报错。"""
    dev = load_raw_cases(EVAL_DIR / "rag_dev_cases.json")
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    dev_kw = {
        kw
        for c in dev["cases"]
        for g in c.get("gold_chunks", ())
        for kw in g.get("must_include", ())
    }
    copied = json.loads(json.dumps(hold["cases"][0]))
    copied["case_id"] = "rag-holdout-999"
    copied["question"] = dev["cases"][0]["question"]
    with pytest.raises(ProtocolError):
        assert_disjoint_splits(
            dev_cases=dev["cases"], holdout_cases=hold["cases"] + [copied]
        )
    assert dev_kw


def test_a_reused_gold_keyword_is_rejected() -> None:
    """同一事实换问法 —— 也必须报错。"""
    dev = load_raw_cases(EVAL_DIR / "rag_dev_cases.json")
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    dev_kw = {
        kw
        for c in dev["cases"]
        for g in c.get("gold_chunks", ())
        for kw in g.get("must_include", ())
    }
    stolen = next(iter(sorted(dev_kw)))
    dup = json.loads(json.dumps(hold["cases"][0]))
    dup["case_id"] = "rag-holdout-999"
    dup["gold_chunks"] = [
        {
            "doc_id": "POL-LEAVE-002",
            "must_include": [stolen],
            "source_start": 1,
            "source_end": 2,
        }
    ]
    with pytest.raises(ProtocolError):
        assert_disjoint_splits(
            dev_cases=dev["cases"], holdout_cases=hold["cases"] + [dup]
        )


def test_a_duplicate_case_id_is_rejected() -> None:
    """**保留集内部出现重复 case_id** —— 也必须报错。

    这不是「开发集与保留集」那条，是**保留集自己内部**：
    两个 case_id 相同的用例，报告里会互相覆盖，
    看起来跑了很多题，实际少了一半。
    """
    dev = load_raw_cases(EVAL_DIR / "rag_dev_cases.json")
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    dup = json.loads(json.dumps(hold["cases"][0]))
    dup["question"] = "一道全新的、绝不重复的问题？"
    with pytest.raises(ProtocolError):
        assert_disjoint_splits(
            dev_cases=dev["cases"], holdout_cases=hold["cases"] + [dup]
        )


# --- 冻结 ---


def test_the_protocol_file_declares_the_frozen_default() -> None:
    p = load_protocol(EVAL_DIR / "retrieval_protocol.yaml")
    assert p.protocol_id == "retrieval-v1"
    assert p.default.profile_id == "E0-bm25"
    # **top_k 与 rrf_k 是两个字段** —— 计划 05 点名的坑
    assert p.default.top_k == 5
    assert p.default.rrf_k == 60
    assert p.default.top_k != p.default.rrf_k or True  # 值可以相同，字段必须分开
    assert p.min_dev_groups == MIN_DEV_GROUPS_BEFORE_FREEZE


def test_the_protocol_separates_top_k_from_rrf_k_in_the_fingerprint() -> None:
    """**改 top_k 必须改指纹** —— 否则冻结记录挡不住「换 k 偷看保留集」。"""
    from dataclasses import replace

    p = load_protocol(EVAL_DIR / "retrieval_protocol.yaml")
    base = p.default.fingerprint()
    assert replace(p.default, top_k=3).fingerprint() != base
    assert replace(p.default, rrf_k=10).fingerprint() != base


def test_the_default_cannot_be_frozen_before_enough_dev_groups() -> None:
    """**开发集跑不满 8 组就不许冻结** —— 「先在开发集完成 8 组」的机器形态。"""
    p = load_protocol(EVAL_DIR / "retrieval_protocol.yaml")
    with pytest.raises(ProtocolError):
        freeze_default(
            protocol=p,
            dev_groups_run=p.min_dev_groups - 1,
            dev_suite_hash="deadbeef",
            path=EVAL_DIR / "_should_not_exist.json",
        )


def test_the_shipped_frozen_default_matches_the_protocol() -> None:
    p = load_protocol(EVAL_DIR / "retrieval_protocol.yaml")
    frozen = load_frozen_default(EVAL_DIR / "retrieval_default_frozen.json")
    verify_frozen(protocol=p, frozen=frozen)
    assert frozen.dev_groups_run >= p.min_dev_groups
    assert frozen.default_fingerprint == p.default.fingerprint()


def test_changing_the_default_after_freezing_is_rejected() -> None:
    """**改默认就跑不了保留集** —— 那次的成绩不是泛化证据。"""
    from dataclasses import replace

    p = load_protocol(EVAL_DIR / "retrieval_protocol.yaml")
    frozen = load_frozen_default(EVAL_DIR / "retrieval_default_frozen.json")
    tampered = replace(p, default=replace(p.default, top_k=3))
    with pytest.raises(ProtocolError):
        verify_frozen(protocol=tampered, frozen=frozen)


def test_freezing_records_the_dev_suite_hash() -> None:
    """冻结记录里要有开发集哈希 —— 事后能证明「跑的就是这份开发集」。"""
    frozen = load_frozen_default(EVAL_DIR / "retrieval_default_frozen.json")
    dev = load_raw_cases(EVAL_DIR / "rag_dev_cases.json")
    assert frozen.dev_suite_hash == suite_hash(dev["cases"])


# --- 保留集哈希 ---


def test_the_shipped_holdout_hashes_match_the_shipped_cases() -> None:
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    hashes = load_holdout_hashes(EVAL_DIR / "rag_holdout_hashes.json")
    verify_holdout_hashes(cases=hold["cases"], hashes=hashes)


def test_an_edited_holdout_case_is_rejected() -> None:
    """**看到某条没做对，改一下题再跑** —— 必须报错。"""
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    hashes = load_holdout_hashes(EVAL_DIR / "rag_holdout_hashes.json")
    tampered = json.loads(json.dumps(hold["cases"]))
    tampered[0]["question"] = "改过的问题？"
    with pytest.raises(ProtocolError):
        verify_holdout_hashes(cases=tampered, hashes=hashes)


def test_an_added_holdout_case_is_rejected() -> None:
    """新增题 —— 也必须报错（走协议变更，不许悄悄加）。"""
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    hashes = load_holdout_hashes(EVAL_DIR / "rag_holdout_hashes.json")
    extra = json.loads(json.dumps(hold["cases"][0]))
    extra["case_id"] = "rag-holdout-999"
    extra["question"] = "全新的一道题？"
    with pytest.raises(ProtocolError):
        verify_holdout_hashes(cases=hold["cases"] + [extra], hashes=hashes)


def test_a_deleted_holdout_case_is_rejected() -> None:
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    hashes = load_holdout_hashes(EVAL_DIR / "rag_holdout_hashes.json")
    with pytest.raises(ProtocolError):
        verify_holdout_hashes(cases=hold["cases"][:-1], hashes=hashes)


def test_the_case_hash_covers_the_question_and_the_gold() -> None:
    """哈希要覆盖题面**和**金标准 —— 改了判分依据也要能发现。"""
    hold = load_raw_cases(EVAL_DIR / "rag_holdout_cases.json")
    base = compute_case_hashes(hold["cases"])
    changed_gold = json.loads(json.dumps(hold["cases"]))
    changed_gold[0]["gold_chunks"][0]["must_include"] = ["改了关键词"]
    assert compute_case_hashes(changed_gold) != base


# --- 保留集白名单 ---


def test_only_the_default_and_registered_controls_run_on_the_holdout() -> None:
    p = load_protocol(EVAL_DIR / "retrieval_protocol.yaml")
    assert p.is_allowed_on_holdout(p.default.profile_id)
    for c in p.allowed_controls:
        assert p.is_allowed_on_holdout(c.profile_id)
        assert c.reason.strip(), c
    assert not p.is_allowed_on_holdout("E3-rerank/some-other-tuner")


def test_an_unregistered_profile_is_refused_on_the_holdout() -> None:
    p = load_protocol(EVAL_DIR / "retrieval_protocol.yaml")
    with pytest.raises(ProtocolError):
        p.assert_allowed_on_holdout("E2-weighted/minmax/bm25:3/dense:1")


# --- 报告里的 top-k 不能写死 ---


def test_the_tuner_row_reports_the_real_top_k() -> None:
    """**键名里的 @N 必须是实跑的 N** —— 计划 05 点名的混称坑。"""
    from dataclasses import replace

    from aiyykf.improvement.retrieval_tuner import RetrievalRow

    row = RetrievalRow(
        label="x",
        family="f",
        hit_rate=1.0,
        recall=1.0,
        mrr=1.0,
        ndcg=1.0,
        fragmentation=0.0,
        cases=1,
        profile_id="E0-bm25",
        k=3,
    )
    d = row.as_dict()
    assert "recall@3" in d, d
    assert "recall@5" not in d, d
    assert d["top_k"] == 3
    assert replace(row, k=5).as_dict()["recall@5"] == 1.0


def test_the_chunk_tuner_row_reports_the_real_top_k() -> None:
    from aiyykf.improvement.chunk_tuner import GridRow

    row = GridRow(
        label="x",
        strategy_id="S1-heading",
        max_chars=600,
        overlap=0,
        keep_heading_path=True,
        chunks=10,
        hit_rate=1.0,
        recall=1.0,
        mrr=1.0,
        ndcg=1.0,
        fragmentation=0.0,
        cases=1,
        k=10,
    )
    d = row.as_dict()
    assert "recall@10" in d, d
    assert "recall@5" not in d, d
    assert d["top_k"] == 10


def test_the_grid_label_no_longer_misspells_rrf_k() -> None:
    """`rkf=` 是拼错的参数名 —— 读报告的人会以为是另一个参数。"""
    from aiyykf.improvement.retrieval_tuner import build_grid

    labels = [g.label for g in build_grid()]
    rrf_rows = [lb for lb in labels if "rrf_k=" in lb]
    assert rrf_rows, labels
    assert not any("rkf=" in lb for lb in labels), labels
