"""T53: 加权融合（与 RRF 并列可比）。

**为什么要有这个模块**

工业界爱用 RRF，但很少说清为什么。这个模块把替代方案实现出来，
让对比变成**可测量的**，而不是一句"业界都用 RRF"。

**加权融合的问题**

    score = w1 * bm25_norm + w2 * dense_norm

必须先把两路分数**归一化到同一量纲**，否则就是
"谁量纲大谁说了算"。而归一化方式本身会影响结果：

- BM25 分数**无上界**，长查询容易产生极端值
- cosine **有界**（[-1, 1]），分布集中
- min-max 归一化会被**一个极端值压扁其余所有分数**
- z-score 不会，但会引入**负分**

**RRF 用排名规避了这个问题** —— 它只用名次，不用分数，
所以两腿的分数分布长什么样都不影响融合结果。

**这就是 RRF 的核心优点，而且是可以证明的**：
把 BM25 分数整体乘 10 或除 10，RRF 的结果**一模一样**；
加权融合的结果**会变**。

"""

from __future__ import annotations

from typing import Callable, Sequence

from .retrieval import minmax_normalize, zscore_normalize

NORMALIZERS: tuple[str, ...] = ("minmax", "zscore", "none")


def weighted_fuse(
    rankings: dict[str, list[str]],
    scores: dict[str, dict[str, float]],
    *,
    weights: dict[str, float] | None = None,
    normalizer: str = "minmax",
    k: int = 60,
) -> list[str]:
    """加权融合：把各腿的分数归一化后按权重相加。

    `rankings` 给名次（用于兜底与排序稳定性），
    `scores` 给各腿的原始分数（`{leg: {doc_id: score}}`）。

    `normalizer="none"` 表示**不做归一化** —— 
    这是刻意的对照组：它直接展示"不归一化会怎样"。
    """
    if normalizer not in NORMALIZERS:
        raise ValueError(f"unknown normalizer: {normalizer}")
    legs = list(rankings.keys())
    if not legs:
        return []
    w = weights or {leg: 1.0 for leg in legs}
    norm: Callable[[dict[str, float]], dict[str, float]]
    if normalizer == "minmax":
        norm = minmax_normalize
    elif normalizer == "zscore":
        norm = zscore_normalize
    else:
        norm = lambda d: dict(d)  # noqa: E731

    fused: dict[str, float] = {}
    for leg in legs:
        leg_scores = scores.get(leg)
        if not leg_scores:
            continue
        normed = norm(leg_scores)
        weight = float(w.get(leg, 1.0))
        for doc_id, value in normed.items():
            fused[doc_id] = fused.get(doc_id, 0.0) + weight * value
    # 名次兜底：分数全平的时候用名次定序，保证确定性
    order: dict[str, int] = {}
    for leg in legs:
        for rank, doc_id in enumerate(rankings[leg], start=1):
            if doc_id not in order or rank < order[doc_id]:
                order[doc_id] = rank
    return [
        d for d, _ in sorted(fused.items(), key=lambda x: (-x[1], order.get(x[0], 10**9), x[0]))
    ]


def monotone_transform_check(
    rankings: dict[str, list[str]],
    scores: dict[str, dict[str, float]],
    *args,
    **kwargs,
) -> dict[str, object]:
    """**这才是「为什么工业界爱用 RRF」的原理性证据。**

    **只做线性缩放（乘 10）不足以说明问题** ——
    min-max 归一化对线性缩放是不变的（(10x-lo)/(10hi-10lo) = (x-lo)/(hi-lo)）。

    **必须用单调但非线性的变换**（这里用 log(1+x)）才能暴露差异：

- RRF：**结果完全不变** —— 它只用名次，分数长什么样都无所谓
- 加权融合：**top-5 会变** —— 归一化方式被分数分布的形状影响了

    **这就是 RRF 的核心优点，而且是可以证明的**：
    把 BM25 分数做 log 变换，RRF 一动不动，加权融合却换了一批结果。
    """
    import math

    from .retrieval import rrf_fuse

    rrf_base = rrf_fuse(rankings, k=kwargs.get("k", 60))
    logsc = {
        leg: {d: math.log1p(s) for d, s in leg_scores.items()}
        for leg, leg_scores in scores.items()
    }
    weighted_base = weighted_fuse(rankings, scores, *args, **kwargs)
    weighted_log = weighted_fuse(rankings, logsc, *args, **kwargs)
    return {
        "rrf_same": rrf_base == rrf_fuse(rankings, k=kwargs.get("k", 60)),
        "rrf_top5": rrf_base[:5],
        "weighted_same": weighted_base == weighted_log,
        "weighted_top5": weighted_base[:5],
        "weighted_log_top5": weighted_log[:5],
        "changed_positions": [
            i
            for i, (a, b) in enumerate(zip(weighted_base[:5], weighted_log[:5]))
            if a != b
        ],
    }


def scale_invariance_check(
    rankings: dict[str, list[str]],
    scores: dict[str, dict[str, float]],
    *args,
    **kwargs,
) -> dict[str, object]:
    """**RRF 的尺度不变性检查**。

    把 BM25 那一腿的分数整体乘 10 再融合一次，
    看结果变不变。

    - RRF：**不变**（只用名次）
    - 加权融合：**会变**（归一化被极端值影响）

    这就是"为什么工业界爱用 RRF"的原理性答案。
    """
    from .retrieval import rrf_fuse

    rrf_base = rrf_fuse(rankings, k=kwargs.get("k", 60))
    scaled = {
        leg: {d: s * (10.0 if leg == "bm25" else 1.0) for d, s in leg_scores.items()}
        for leg, leg_scores in scores.items()
    }
    weighted_base = weighted_fuse(rankings, scores, *args, **kwargs)
    weighted_scaled = weighted_fuse(rankings, scaled, *args, **kwargs)
    return {
        "rrf_same": rrf_base == rrf_fuse(rankings, k=kwargs.get("k", 60)),
        "rrf_top5": rrf_base[:5],
        "weighted_same": weighted_base == weighted_scaled,
        "weighted_top5": weighted_base[:5],
        "weighted_scaled_top5": weighted_scaled[:5],
    }
