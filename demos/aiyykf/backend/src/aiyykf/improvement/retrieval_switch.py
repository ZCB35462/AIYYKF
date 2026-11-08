"""T55: 检索配置切换 + 切换前回归门禁。

**规则（复用 08 计划的发布门禁思路）**：

> 管理后台可以切换检索配置（策略 / 参数 / profile），
> **切换后要跑一次回归评测，不通过就不许切。**

**为什么必须有这道门禁**

调参最危险的动作不是调不出好结果，而是**调出一个看起来更好、
实际把别的场景搞坏了的结果**。

单看一个指标（比如平均 Recall）涨了 0.01 就切，
很可能是因为**某一条用例的分数暴涨把平均值抬起来了**，
而另外十几条悄悄掉了。

所以门禁必须比对着**用例级**的结果看：
**每一条都不能变差**（或者变差的条数在允许范围内且要说清）。

**门禁的语义跟 09-T42 一致**：

- 不通过 → **明确拒绝**，返回是哪几条用例退化了
- 没跑 → **也拒绝**（不能因为「没来得及跑」就放行）

"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Sequence

from ..knowledge.pipeline import RetrievalProfile
from .retrieval_metrics import RankedChunk


@dataclass(frozen=True)
class RegressionCaseResult:
    """一条用例在两套配置下的对比。"""

    case_id: str
    question: str
    baseline_score: float
    candidate_score: float

    @property
    def delta(self) -> float:
        return self.candidate_score - self.baseline_score

    @property
    def regressed(self) -> bool:
        """**退化了** —— 分数严格变差。"""
        return self.delta < 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "question": self.question,
            "baseline_score": round(self.baseline_score, 6),
            "candidate_score": round(self.candidate_score, 6),
            "delta": round(self.delta, 6),
            "regressed": self.regressed,
        }


@dataclass(frozen=True)
class RegressionVerdict:
    """回归门禁的裁决。"""

    allowed: bool
    reason: str = ""
    regressed_cases: tuple[RegressionCaseResult, ...] = ()
    improved_cases: tuple[RegressionCaseResult, ...] = ()
    baseline_profile: str = ""
    candidate_profile: str = ""
    baseline_score: float | None = None
    candidate_score: float | None = None
    evaluated_cases: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "baseline_profile": self.baseline_profile,
            "candidate_profile": self.candidate_profile,
            "baseline_score": (
                None if self.baseline_score is None else round(self.baseline_score, 6)
            ),
            "candidate_score": (
                None if self.candidate_score is None else round(self.candidate_score, 6)
            ),
            "evaluated_cases": self.evaluated_cases,
            "regressed_cases": [c.as_dict() for c in self.regressed_cases],
            "improved_cases": [c.as_dict() for c in self.improved_cases],
        }


def evaluate_regression(
    *,
    baseline: Sequence[tuple[str, str, float]],
    candidate: Sequence[tuple[str, str, float]],
    baseline_profile: str = "",
    candidate_profile: str = "",
    max_regressions: int = 0,
    min_score_delta: float = 0.0,
) -> RegressionVerdict:
    """**逐条对比两套配置的回归结果**。

    `baseline` / `candidate` 的元素是 `(case_id, question, score)`。

    **规则**：

    - 候选里少了一条基线用例 → 直接拒绝（**用例被漏掉了**）
    - 退化的条数超过 `max_regressions` → 拒绝
    - 平均分没涨超过 `min_score_delta` → 拒绝（**没收益就不该切**）

    **「没跑」和「跑了但没跑够」都不放行** ——
    门禁的价值就在于它会挡人，不放行才是它的正常状态。
    """
    base_map = {cid: (q, s) for cid, q, s in baseline}
    cand_map = {cid: (q, s) for cid, q, s in candidate}

    missing = [cid for cid in base_map if cid not in cand_map]
    if missing:
        missing_preview = ", ".join(missing[:5])
        return RegressionVerdict(
            allowed=False,
            reason=(
                f"候选配置少跑了 {len(missing)} 条基线用例"
                f"（{missing_preview}）—— 用例被漏掉了，不能比"
            ),
            baseline_profile=baseline_profile,
            candidate_profile=candidate_profile,
            evaluated_cases=len(cand_map),
        )

    if not base_map:
        return RegressionVerdict(
            allowed=False,
            reason="没有基线用例 —— 没有基线就没法判断退化",
            baseline_profile=baseline_profile,
            candidate_profile=candidate_profile,
        )

    results: list[RegressionCaseResult] = []
    for cid, (q, base_score) in base_map.items():
        cq, cand_score = cand_map[cid]
        results.append(
            RegressionCaseResult(
                case_id=cid,
                question=q,
                baseline_score=base_score,
                candidate_score=cand_score,
            )
        )
    regressed = tuple(r for r in results if r.regressed)
    improved = tuple(r for r in results if r.delta > 0)
    base_avg = sum(r.baseline_score for r in results) / len(results)
    cand_avg = sum(r.candidate_score for r in results) / len(results)

    if len(regressed) > max_regressions:
        return RegressionVerdict(
            allowed=False,
            reason=(
                f"有 {len(regressed)} 条用例退化（允许 {max_regressions} 条）："
                + "; ".join(f"{r.case_id} {r.delta:+.4f}" for r in regressed[:5])
            ),
            regressed_cases=regressed,
            improved_cases=improved,
            baseline_profile=baseline_profile,
            candidate_profile=candidate_profile,
            baseline_score=base_avg,
            candidate_score=cand_avg,
            evaluated_cases=len(results),
        )

    delta = cand_avg - base_avg
    # **要求严格改善** —— min_score_delta=0.0（默认）时也要真的变好，
    # 否则「切了但一点没变」也会被放行，那等于白冒风险。
    #
    # 显式给一个负数 = 调用方明确表示「可以接受持平或略降」，
    # 这时用它当阈值。**默认（0.0）不等于「随便切」。**
    required = min_score_delta if min_score_delta < 0 else max(min_score_delta, 1e-9)
    if delta < required:
        return RegressionVerdict(
            allowed=False,
            reason=(
                f"平均分没改善（{base_avg:.4f} → {cand_avg:.4f}，"
                f"要求至少 {required:+.6f}）—— 没收益就不该切"
            ),
            regressed_cases=regressed,
            improved_cases=improved,
            baseline_profile=baseline_profile,
            candidate_profile=candidate_profile,
            baseline_score=base_avg,
            candidate_score=cand_avg,
            evaluated_cases=len(results),
        )

    return RegressionVerdict(
        allowed=True,
        reason=(
            f"{len(results)} 条用例无退化，平均分 {base_avg:.4f} → {cand_avg:.4f}"
        ),
        regressed_cases=regressed,
        improved_cases=improved,
        baseline_profile=baseline_profile,
        candidate_profile=candidate_profile,
        baseline_score=base_avg,
        candidate_score=cand_avg,
        evaluated_cases=len(results),
    )


def profile_from_overrides(overrides: dict[str, Any]) -> RetrievalProfile:
    """把配置字典变成 `RetrievalProfile`。

    **只认白名单里的键** —— 未知键直接报错，
    而不是静默忽略（静默忽略会让人以为切换生效了）。
    """
    from ..knowledge.pipeline import PROFILE_E0

    allowed = {
        "mode",
        "embedding_profile",
        "rerank_profile",
        "bm25_k1",
        "bm25_b",
        "tokenizer",
        "rrf_k",
        "fusion",
        "fusion_normalizer",
        "recall_depth",
        "rerank_top_n",
    }
    unknown = set(overrides) - allowed
    if unknown:
        raise ValueError(f"unknown retrieval config keys: {sorted(unknown)}")
    merged = {"mode": "E0", **overrides}
    return RetrievalProfile(**merged)



def run_regression_for_profiles(
    *,
    corpus_dir: Path | str,
    cases: Sequence[Any],
    baseline: RetrievalProfile,
    candidate: RetrievalProfile,
    k: int = 5,
) -> tuple[list[tuple[str, str, float]], list[tuple[str, str, float]]]:
    """**跑两遍检索评测** —— 基线一遍、候选一遍。

    返回 `(baseline_rows, candidate_rows)`，每行是 `(case_id, question, ndcg)`。

    **用 NDCG 而不是平均分做逐条对比** ——
    NDCG 考虑了排序位置，Recall 只看有没有命中，
    排序退化了但命中还在的话 Recall 看不出来。
    """
    from .retrieval_metrics import score_case
    from ..knowledge.chunking_config import load_chunking_config
    from ..knowledge.corpus import load_corpus
    from ..knowledge.pipeline import hybrid_retrieve
    from ..knowledge.retrieval import build_lexicon
    from ..knowledge.splitters import chunk_by_strategy

    docs = load_corpus(corpus_dir)
    cfg = load_chunking_config()
    chunks: list[Any] = []
    for doc in docs:
        chunks.extend(chunk_by_strategy(doc, cfg.default))
    pool = [
        RankedChunk(chunk_id=c.chunk_id, doc_id=c.doc_id, text=c.text, rank=0)
        for c in chunks
    ]

    # 词典类分词策略（maxmatch / keyword）**必须有词典** ——
    # 没有词典时检索层会直接报错（不静默降级）。
    # 这里从语料现算一份，两套配置用**同一份**，保证可比。
    lexicon = build_lexicon(d.body for d in docs)

    def _with_lexicon(profile: RetrievalProfile) -> RetrievalProfile:
        if profile.tokenizer in ("maxmatch", "keyword") and profile.lexicon is None:
            return replace(profile, lexicon=frozenset(lexicon))
        return profile

    def _run(profile: RetrievalProfile) -> list[tuple[str, str, float]]:
        profile = _with_lexicon(profile)
        rows: list[tuple[str, str, float]] = []
        for case in cases:
            if getattr(case, "expect_reject", False):
                continue
            hits = hybrid_retrieve(case.question, chunks, profile, k=k)
            ranked = [
                RankedChunk(
                    chunk_id=h.chunk_id,
                    doc_id=h.doc_id,
                    text=h.text,
                    rank=i + 1,
                )
                for i, h in enumerate(hits)
            ]
            score = score_case(case, ranked, k=k, all_chunks=pool)
            rows.append((case.case_id, case.question, float(score.ndcg)))
        return rows

    return _run(baseline), _run(candidate)


def gate_config_switch(
    *,
    corpus_dir: Path | str,
    cases: Sequence[Any],
    baseline: RetrievalProfile,
    candidate: RetrievalProfile,
    k: int = 5,
    max_regressions: int = 0,
    min_score_delta: float = 0.0,
) -> RegressionVerdict:
    """**跑回归 + 出裁决** —— 不通过就不许切。"""
    base_rows, cand_rows = run_regression_for_profiles(
        corpus_dir=corpus_dir,
        cases=cases,
        baseline=baseline,
        candidate=candidate,
        k=k,
    )
    return evaluate_regression(
        baseline=base_rows,
        candidate=cand_rows,
        baseline_profile=baseline.profile_id,
        candidate_profile=candidate.profile_id,
        max_regressions=max_regressions,
        min_score_delta=min_score_delta,
    )
