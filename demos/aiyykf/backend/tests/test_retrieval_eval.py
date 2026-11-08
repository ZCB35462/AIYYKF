"""T50 检索层评测 runner 的测试。

守三件事：
1. 报告**必须**带切片参数指纹 —— 否则换了策略就分不清是哪一版的结果
2. 没标 gold_chunks 的用例**不计入块级分母** —— 不能拿 0 充数
3. 拒答类用例**不算高分** —— 不能因为"没检索到"就当对
"""

from __future__ import annotations

from pathlib import Path

from aiyykf.core.assets import corpus_dir
from aiyykf.improvement.retrieval_eval import (
    ChunkingFingerprint,
    build_chunks,
    load_retrieval_cases,
    run_retrieval_eval,
)
from aiyykf.knowledge.pipeline import PROFILE_E0, PROFILE_E2, PROFILE_E3

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


def test_the_shipped_dev_suite_loads_with_its_annotations() -> None:
    cases = load_retrieval_cases(EVAL_DIR)
    assert len(cases) == 36, len(cases)
    answerable = [c for c in cases if c.expected_doc_id]
    assert len(answerable) == 27, len(answerable)
    # 每条可答题都必须有块级标注 —— 这正是 T50 的核心要求
    assert all(c.gold_chunks for c in answerable)
    # 拒答题不能有块级标注（否则会污染块级分母）
    rejects = [c for c in cases if c.expect_reject]
    assert len(rejects) == 9, len(rejects)
    assert all(not c.gold_chunks for c in rejects)


def test_every_gold_chunk_names_its_keywords() -> None:
    """按内容标注而不是按块序号 —— 切片策略变了序号就变。"""
    cases = load_retrieval_cases(EVAL_DIR)
    for c in cases:
        for g in c.gold_chunks:
            assert g.must_include, (c.case_id, g)
            assert g.rationale, (c.case_id, g)


def test_the_report_carries_the_chunking_fingerprint() -> None:
    """切片参数指纹 —— 换了策略不写清楚，等于混着报数字。"""
    cases = load_retrieval_cases(EVAL_DIR)
    rep = run_retrieval_eval(
        corpus_dir=corpus_dir(),
        cases=cases,
        profile=PROFILE_E2,
        k=5,
        max_chars=320,
        overlap=30,
    )
    d = rep.as_dict()
    assert d["chunking"]["max_chars"] == 320
    assert d["chunking"]["overlap"] == 30
    assert "max_chars=320" in d["chunking_fingerprint"]
    assert d["embedding_profile"] == "hash-v1"
    assert d["profile_id"].startswith("E2")


def test_the_report_lists_every_profile_label() -> None:
    """E0/E2/E3 的 profile_id 必须不同 —— 否则报告会混着报数字。"""
    cases = load_retrieval_cases(EVAL_DIR)
    ids = set()
    for prof in (PROFILE_E0, PROFILE_E2, PROFILE_E3):
        rep = run_retrieval_eval(corpus_dir=corpus_dir(), cases=cases, profile=prof)
        ids.add(rep.as_dict()["profile_id"])
    assert len(ids) == 3, ids


def test_the_reject_cases_are_not_counted_as_high_scores() -> None:
    """拒答题单列，不能混进块级分母。"""
    cases = load_retrieval_cases(EVAL_DIR)
    rep = run_retrieval_eval(corpus_dir=corpus_dir(), cases=cases, profile=PROFILE_E2)
    d = rep.as_dict()
    assert d["metrics"]["cases"] == 27, d["metrics"]["cases"]
    assert any("expect_reject" in n for n in d["notes"]), d["notes"]


def test_the_report_can_answer_whether_chunking_is_the_bottleneck() -> None:
    """**这才是这个模块存在的意义**。

    把块切碎，块级指标必须变差 —— 否则这个指标测不出东西。

    **T17 改（2026-11-08）**：原来这条断言跑在**段落切**（S0）上，
    因为 `run_retrieval_eval` 默认用 `chunk_document(400/40)`。
    现在默认跟生产一致（S1 标题切），实测发现：

    - S1 标题切在 max_chars 120 时**碎片率仍是 0** ——
      标题边界本身就是语义边界，条款不会被从中间劈开；
    - 要到 max_chars 40 才会出现碎片（实测 rag-dev-005 在 40 字时被劈成两块）。

    所以断言改成**显式指定策略**，并在两个策略上分别验证：

    - S0 段落切：400 -> 120，碎片率上升（段落切会把条款劈开）
    - S1 标题切：600 -> 40，碎片率才上升（标题切更抗碎）

    **这不是把断言放宽** —— 是把「哪个策略在什么尺寸下开始碎」
    这个事实测出来。只断言 recall 变差会把碎片率指标整个丢掉。
    """
    cases = load_retrieval_cases(EVAL_DIR)

    # --- S0 段落切：条款会被劈开 ---
    coarse = run_retrieval_eval(
        corpus_dir=corpus_dir(),
        cases=cases,
        profile=PROFILE_E2,
        strategy_id="S0-paragraph",
        max_chars=400,
        overlap=40,
    ).as_dict()["metrics"]
    fine = run_retrieval_eval(
        corpus_dir=corpus_dir(),
        cases=cases,
        profile=PROFILE_E2,
        strategy_id="S0-paragraph",
        max_chars=120,
        overlap=20,
    ).as_dict()["metrics"]
    # 切碎之后 recall 必须掉（文档还在 top-k，但正确的块召不回）
    assert fine["recall@k"] < coarse["recall@k"], (coarse, fine)
    assert fine["chunk_fragmentation_rate"] > coarse["chunk_fragmentation_rate"], (
        coarse,
        fine,
    )

    # --- S1 标题切：更抗碎，但切到足够小还是会碎 ---
    s1_coarse = run_retrieval_eval(
        corpus_dir=corpus_dir(), cases=cases, profile=PROFILE_E2
    ).as_dict()["metrics"]
    s1_fine = run_retrieval_eval(
        corpus_dir=corpus_dir(),
        cases=cases,
        profile=PROFILE_E2,
        strategy_id="S1-heading",
        max_chars=40,
        overlap=5,
    ).as_dict()["metrics"]
    assert (
        s1_fine["chunk_fragmentation_rate"] > s1_coarse["chunk_fragmentation_rate"]
    ), (s1_coarse, s1_fine)


def test_the_chunk_pool_grows_when_max_chars_shrinks() -> None:
    a = len(build_chunks(corpus_dir(), max_chars=400, overlap=40))
    b = len(build_chunks(corpus_dir(), max_chars=120, overlap=20))
    assert b > a, (a, b)


def test_the_fingerprint_is_stable() -> None:
    f = ChunkingFingerprint(strategy="paragraph-v1", max_chars=400, overlap=40)
    assert f.fingerprint() == "paragraph-v1/max_chars=400/overlap=40"
    assert f.as_dict()["strategy"] == "paragraph-v1"



def test_the_end_to_end_suite_hash_is_unaffected_by_the_annotations() -> None:
    """块级标注**不进**端到端 suite_hash。

    理由：suite_hash 锁的是"判分题面"（问题 + 期望 + 拒答标记），
    块级标注只服务检索层指标，不参与端到端判分。
    把标注算进去会让所有已存档的评测报告瞬间失效 ——
    而标注**没有改变任何一道题的问法或期望**。
    """
    from aiyykf.improvement.evaluation_runner import load_cases, suite_hash

    cases = load_cases(EVAL_DIR / "rag_dev_cases.json")
    assert all(c.gold_chunks for c in cases if not c.expect_reject)
    # 同一份题面（去掉标注）算出的哈希必须与带标注的一致
    stripped = [c.model_copy(update={"gold_chunks": ()}) for c in cases]
    assert suite_hash(cases) == suite_hash(stripped)
