"""E0–E3 hybrid retrieval profiles (T10-real).

Modes
-----
- E0: BM25 only
- E1: dense cosine only (Qdrant if the caller passes an available store,
  else numpy-free Python cosine over embeddings)
- E2: RRF fusion of BM25 + dense rankings
- E3: E2 candidates reranked (default lexical overlap; API rerank pluggable)

Every result carries ``profile_id`` / ``mode`` / ``embedding_profile`` /
``rerank_profile``. Never report E0–E3 numbers without that profile id —
``hash-v1`` is explicitly not production embedding quality.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .embeddings import EmbeddingProvider, cosine_similarity, default_embedding_provider
from .rerank import LexicalOverlapReranker, RerankProvider
from .retrieval import BM25Index, rrf_scores
from .splitters import Chunk
from .vector import QdrantVectorStore

_VALID_MODES = ("E0", "E1", "E2", "E3")


@dataclass(frozen=True)
class RetrievalProfile:
    """Which E-mode to run, plus default labeling for the stack in use.

    **T53**：新增可扫参数（BM25 k1/b、中文分词策略、RRF k、融合方式与权重、
    召回深度、重排输出条数）。

    **E0–E3 四个常量保持原样** —— 默认值就是原来的行为，
    改了默认值等于改了基线，那是另一回事。
    """

    mode: str
    embedding_profile: str | None = None
    rerank_profile: str | None = None
    # --- T53 可扫参数（默认值 = 原行为） ---
    # BM25
    bm25_k1: float = 1.5
    bm25_b: float = 0.75
    # 中文分词策略：bigram | unigram | maxmatch | keyword
    tokenizer: str = "bigram"
    # RRF 的 k
    rrf_k: int = 60
    # 融合方式：rrf | weighted
    fusion: str = "rrf"
    # 加权融合的权重与归一化方式
    fusion_weights: tuple[tuple[str, float], ...] = ()
    fusion_normalizer: str = "minmax"
    # 召回深度（送进融合/重排的候选数）
    recall_depth: int = 0        # 0 = 不限（用全部）
    # 重排后取多少条
    rerank_top_n: int = 0        # 0 = 不限
    # T55: 词典类分词策略（maxmatch / keyword）需要词典 ——
    # **没有词典就报错，不静默降级**（降级了就测不出这个策略到底行不行）。
    lexicon: frozenset[str] | None = None

    def __post_init__(self) -> None:
        if self.mode not in _VALID_MODES:
            raise ValueError(f"unknown retrieval mode: {self.mode}")
        if self.fusion not in ("rrf", "weighted"):
            raise ValueError(f"unknown fusion: {self.fusion}")

    @property
    def profile_id(self) -> str:
        """**规范化标签 —— 不随参数变化。**

        这个字符串是**已有契约**（API 响应、评测报告、
        回归测试都依赖它）。把参数塞进来会让标签随调参漂移，
        存档的报告就再也对不上了。

        参数指纹走另一个属性 `param_fingerprint`。
        """
        return result_profile_id(self.mode, self.embedding_profile, self.rerank_profile)

    @property
    def param_fingerprint(self) -> str:
        """**参数指纹** —— 把可扫参数拼进一个字符串。

        用途：调参报告里每一行都要能追溯到具体配置。
        它**不进** `profile_id`，因为 profile_id 是规范化标签。

        **指纹必须能唯一确定配置**（2026-11-08 修）。
        原实现漏了 `mode` 与 `fusion_weights`，后果是：
        - `E0` 与 `E2-rrf/k=60` 指纹相同 —— 但它们是**两套完全不同的检索栈**；
        - 4 个加权融合权重比（1:1 / 2:1 / 1:2 / 3:1）指纹全部相同 ——
          **「加权融合权重有没有用」这个问题，用指纹根本回答不了**。

        **教训**：指纹的唯一职责是「追溯到具体配置」。
        少写一个字段，它就不再是指纹，只是标签。
        """
        weights = ",".join(
            f"{name}:{value:g}" for name, value in self.fusion_weights
        ) or "-"
        return (
            f"mode={self.mode}"
            f"#embed={self.embedding_profile or '-'}"
            f"#rerank={self.rerank_profile or '-'}"
            f"#tok={self.tokenizer}#k1={self.bm25_k1:g}#b={self.bm25_b:g}"
            f"#fusion={self.fusion}#rrfk={self.rrf_k}"
            f"#norm={self.fusion_normalizer}"
            f"#w={weights}"
            f"#depth={self.recall_depth}#topn={self.rerank_top_n}"
        )


PROFILE_E0 = RetrievalProfile(mode="E0")
PROFILE_E1 = RetrievalProfile(mode="E1", embedding_profile="hash-v1")
PROFILE_E2 = RetrievalProfile(mode="E2", embedding_profile="hash-v1")
PROFILE_E3 = RetrievalProfile(
    mode="E3", embedding_profile="hash-v1", rerank_profile="lex-overlap-v1"
)


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    doc_id: str
    text: str
    score: float
    score_kind: str  # bm25 | cosine | rrf | lex_overlap
    mode: str
    profile_id: str
    embedding_profile: str | None
    rerank_profile: str | None
    # T55: 引用要带标题路径 —— 读者一眼看出「引的是哪一章哪一条」。
    heading_path: tuple[str, ...] = ()


def result_profile_id(
    mode: str, embedding_profile: str | None, rerank_profile: str | None
) -> str:
    """Canonical profile label recorded on every retrieved chunk."""
    if mode == "E0":
        return "E0-bm25"
    emb = embedding_profile or "unspecified"
    if mode == "E1":
        return f"E1-dense/{emb}"
    if mode == "E2":
        return f"E2-rrf/{emb}"
    if mode == "E3":
        return f"E3-rrf-rerank/{emb}/{rerank_profile or 'lex-overlap-v1'}"
    raise ValueError(f"unknown retrieval mode: {mode}")


def hybrid_retrieve(
    query: str,
    chunks: Sequence[Chunk],
    profile: RetrievalProfile,
    *,
    k: int = 5,
    embedding_provider: EmbeddingProvider | None = None,
    reranker: RerankProvider | None = None,
    vector_store: QdrantVectorStore | None = None,
) -> list[RetrievedChunk]:
    """Retrieve chunks under the profile's E-mode with real scores only.

    K03：profile 是检索参数的**唯一权威** —— rrf_k 以前还有第二个来源
    （本函数的 rrf_k kwarg，默认 60），把 profile.rrf_k 盖掉：调参扫描的
    rrf_k 根本没生效，和 T55 修的 k1/b 丢失是同一个病。双源已收敛：
    要改 rrf_k 就改 profile（发布配置经 core/retrieval_settings 解析进来）。
    """
    if k <= 0:
        raise ValueError("k must be positive")
    pool = list(chunks)
    if not pool:
        return []
    mode = profile.mode
    if mode == "E0":
        # T55 修：**E0 之前把 profile 里的 k1 / b / tokenizer 全丢了** ——
        # 每次都用默认值。后果是「参数扫描」扫的其实是同一个配置，
        # 结论必然是「参数之间没差别」。
        # **这是个会骗人的 bug**：它让调参看起来像做了，其实没生效。
        return _hits_from_pairs(
            pool,
            _bm25_ranked(
                query,
                pool,
                k1=profile.bm25_k1,
                b=profile.bm25_b,
                tokenizer=profile.tokenizer,
                lexicon=profile.lexicon,
            )[:k],
            "bm25",
            "E0",
            None,
            None,
            None,
        )
    provider = embedding_provider or default_embedding_provider()
    if mode == "E1":
        pairs = _dense_ranked(query, pool, provider, vector_store=vector_store)[:k]
        return _hits_from_pairs(
            pool,
            pairs,
            "cosine",
            "E1",
            provider.profile_id,
            None,
            result_profile_id("E1", provider.profile_id, None),
        )
    if mode not in ("E2", "E3"):
        raise ValueError(f"unknown retrieval mode: {mode}")

    bm25_pairs = _bm25_ranked(
        query,
        pool,
        k1=profile.bm25_k1,
        b=profile.bm25_b,
        tokenizer=profile.tokenizer,
        lexicon=profile.lexicon,
    )
    dense_pairs = _dense_ranked(query, pool, provider, vector_store=vector_store)
    depth = profile.recall_depth if profile.recall_depth > 0 else len(pool)
    rankings = {
        "bm25": [cid for cid, _ in bm25_pairs][:depth],
        "dense": [cid for cid, _ in dense_pairs][:depth],
    }
    raw_scores = {
        "bm25": {cid: float(s) for cid, s in bm25_pairs},
        "dense": {cid: float(s) for cid, s in dense_pairs},
    }
    if profile.fusion == "weighted":
        from .fusion import weighted_fuse

        weights = dict(profile.fusion_weights) or None
        fused_ids = weighted_fuse(
            rankings,
            raw_scores,
            weights=weights,
            normalizer=profile.fusion_normalizer,
            k=profile.rrf_k,
        )
        scores = {cid: 0.0 for cid in fused_ids}
    else:
        scores = rrf_scores(rankings, k=profile.rrf_k)
        fused_ids = [
            d for d, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        ]
    # QA 回归（D3）：单腿断层第一的块被另一腿稀释 → 各腿前 2 名保底进池
    from ..knowledge.retrieval import rescue_leg_tops

    fused_ids = rescue_leg_tops(fused_ids, rankings, k=k, per_leg=2)
    if mode == "E2":
        return _hits_from_pairs(
            pool,
            [(cid, scores[cid]) for cid in fused_ids[:k]],
            "rrf",
            "E2",
            provider.profile_id,
            None,
            result_profile_id("E2", provider.profile_id, None),
        )

    rr = reranker or LexicalOverlapReranker()
    by_id = {c.chunk_id: c for c in pool}
    reranked = rr.rerank(query, [(cid, by_id[cid].text) for cid in fused_ids])
    top_n = profile.rerank_top_n if profile.rerank_top_n > 0 else len(reranked)
    return _hits_from_pairs(
        pool,
        reranked[:top_n],
        "lex_overlap",
        "E3",
        provider.profile_id,
        rr.profile_id,
        result_profile_id("E3", provider.profile_id, rr.profile_id),
    )


def _hits_from_pairs(
    pool: Sequence[Chunk],
    pairs: Sequence[tuple[str, float]],
    score_kind: str,
    mode: str,
    embedding_profile: str | None,
    rerank_profile: str | None,
    profile_id: str | None,
) -> list[RetrievedChunk]:
    by_id = {c.chunk_id: c for c in pool}
    label = profile_id or result_profile_id(mode, embedding_profile, rerank_profile)
    out: list[RetrievedChunk] = []
    for cid, score in pairs:
        c = by_id[cid]
        out.append(
            RetrievedChunk(
                chunk_id=cid,
                doc_id=c.doc_id,
                text=c.text,
                score=score,
                score_kind=score_kind,
                mode=mode,
                profile_id=label,
                embedding_profile=embedding_profile,
                rerank_profile=rerank_profile,
                heading_path=tuple(c.heading_path),
            )
        )
    return out


def _bm25_ranked(
    query: str,
    pool: Sequence[Chunk],
    *,
    k1: float = 1.5,
    b: float = 0.75,
    tokenizer: str = "bigram",
    lexicon: frozenset[str] | None = None,
) -> list[tuple[str, float]]:
    """BM25 排序。**k1 / b / tokenizer / lexicon 可注入** —— T53/T55 用它们做参数扫描。"""
    index = BM25Index(k1=k1, b=b, tokenizer=tokenizer, lexicon=lexicon)
    for c in pool:
        index.add(c.chunk_id, c.text)
    return [(h.doc_id, h.score) for h in index.search(query, k=len(pool))]




# ---------------------------------------------------------------------------
# M2 O03：纯检索诊断 —— 授权候选 + 排名/过滤 + 版本指纹；不发模型请求
# ---------------------------------------------------------------------------


def diagnose_retrieval(
    question: str,
    ctx: Any,
    profile: RetrievalProfile,
    *,
    chunks: Sequence[Any],
    k: int = 5,
    embedding_provider: Any = None,
    reranker: Any = None,
    vector_store: Any = None,
    allowed_doc_ids: Sequence[str] | None = None,
    doc_versions: Mapping[str, str] | None = None,
    applicable_versions: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """纯检索诊断（与「生成试答」分开）：**不发任何模型请求**。

    返回授权候选（带排名/评分/指纹）、被过滤的命中（带原因）与版本指纹。
    授权/版本过滤在这里如实记因 —— 过滤不是「没检索到」，两者的修法不同。
    """
    hits = hybrid_retrieve(
        question,
        chunks,
        profile,
        k=k,
        embedding_provider=embedding_provider,
        reranker=reranker,
        vector_store=vector_store,
    )
    allowed = {str(d) for d in (allowed_doc_ids or ())}
    versions = dict(doc_versions or {})
    required_versions = dict(applicable_versions or {})

    candidates: list[dict[str, Any]] = []
    filtered: list[dict[str, Any]] = []
    for rank, hit in enumerate(hits, start=1):
        entry = {
            "rank": rank,
            "chunk_id": hit.chunk_id,
            "doc_id": hit.doc_id,
            "score": round(float(hit.score), 6),
            "score_kind": hit.score_kind,
            "profile_id": hit.profile_id,
            "heading_path": list(hit.heading_path),
        }
        if allowed_doc_ids is not None and hit.doc_id not in allowed:
            filtered.append({**entry, "reason": "无权（不在当前授权文档范围）"})
            continue
        want = required_versions.get(hit.doc_id)
        have = versions.get(hit.doc_id)
        if want is not None and have is not None and str(have) != str(want):
            filtered.append(
                {
                    **entry,
                    "reason": f"版本不适用（文档版本 {have} ≠ 作答时点适用版本 {want}）",
                }
            )
            continue
        candidates.append(entry)

    fingerprints = {
        doc_id: str(versions.get(doc_id, ""))
        for doc_id in sorted({c["doc_id"] for c in candidates})
    }
    return {
        "question": question,
        "profile": {
            "id": result_profile_id(profile.mode, profile.embedding_profile, profile.rerank_profile),
            "fingerprint": profile.param_fingerprint,
        },
        "candidates": candidates,
        "filtered": filtered,
        "version_fingerprints": fingerprints,
        "model_called": False,
    }



def _vector_key(chunk: Chunk) -> str:
    return f"{chunk.version_id}#{chunk.ordinal}" if chunk.version_id else chunk.chunk_id


def _dense_ranked(
    query: str,
    pool: Sequence[Chunk],
    provider: EmbeddingProvider,
    *,
    vector_store: QdrantVectorStore | None = None,
) -> list[tuple[str, float]]:
    if vector_store is not None and vector_store.available():
        if getattr(vector_store, 'read_only', False):
            if getattr(vector_store,'embedding_profile',provider.profile_id)!=provider.profile_id:
                return _dense_ranked(query,pool,provider,vector_store=None)
            versioned_keys = getattr(vector_store, 'versioned_keys', False)
            if versioned_keys is None:
                return _dense_ranked(query,pool,provider,vector_store=None)
            keys = {(_vector_key(c) if versioned_keys else c.chunk_id): c.chunk_id for c in pool}
            allowed = list(keys)
            qvec = provider.embed([query])[0]
            raw = vector_store.search(qvec, k=len(pool), allowed_ids=allowed)
            allowed_set = set(allowed)
            return [(keys[cid],float(score)) for cid,score,_meta in raw if cid in allowed_set]
        # H5：全量替换语义收敛到 rebuild_vector_index（清旧包残留点），
        # _dense_ranked 复用它 —— 索引与当前池一致后本地排序。
        rebuild_vector_index(pool, provider, vector_store)
        qvec = provider.embed([query])[0]
        raw = vector_store.search(qvec, k=len(pool))
        keys = {_vector_key(c): c.chunk_id for c in pool}
        return [(keys[cid], float(score)) for cid, score, _meta in raw if cid in keys]
    vectors = provider.embed([c.text for c in pool])
    qvec = provider.embed([query])[0]
    scored = [
        (c.chunk_id, cosine_similarity(qvec, vec)) for c, vec in zip(pool, vectors)
    ]
    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored


# ---------------------------------------------------------------------------
# H5：向量索引重建与自愈（修 KH-INDEX-001：切包后索引陈旧且无法重建）
# ---------------------------------------------------------------------------

#: 索引身份与自愈状态存取键（复用 runtime config store，不新增存储层）
INDEX_FINGERPRINT_KEY = "knowledge.index.fingerprint"
INDEX_LAST_ERROR_KEY = "knowledge.index.last_error"
INDEX_LAST_BUILT_KEY = "knowledge.index.last_built_at"
INDEX_COUNTS_KEY = "knowledge.index.counts"

_EMBED_BATCH = 32


def compute_index_fingerprint(
    *,
    pack_id: str,
    docs: Sequence[Any],
    chunking_fp: str,
    embedding_profile: str,
) -> str:
    """索引身份 = sha256(包标识 + 每篇 doc content_hash 汇总 + chunking 指纹 + embedding 模型)。

    任一输入变化（切包/改文档/改切片策略/换 embedding 模型）→ 指纹变 → 重建。
    """
    import hashlib

    from .corpus import content_hash

    h = hashlib.sha256()
    h.update(b'versioned-document-keys-v1')
    h.update(str(pack_id).encode("utf-8"))
    for doc in sorted(docs, key=lambda d: str(getattr(d, "doc_id", ""))):
        h.update(str(getattr(doc, "doc_id", "")).encode("utf-8"))
        metadata = {key: getattr(doc, key, '') for key in ('version', 'version_id', 'title', 'category',
            'status', 'effective_range', 'applicability_event', 'read_scopes', 'transition_rule')}
        h.update(json.dumps(metadata, sort_keys=True, ensure_ascii=False).encode('utf-8'))
        h.update(content_hash(str(getattr(doc, "body", "") or "")).encode("utf-8"))
    h.update(str(chunking_fp).encode("utf-8"))
    h.update(str(embedding_profile).encode("utf-8"))
    return h.hexdigest()


def rebuild_vector_index(
    chunks: Sequence[Any],
    provider: EmbeddingProvider,
    vector_store: QdrantVectorStore,
    *,
    deadline: float | None = None,
) -> dict[str, int]:
    """**全量替换**向量索引（清掉旧包残留点）—— 重建/自愈的唯一入口。

    复用 _dense_ranked 的全替换语义（replace_all：先删不在本次集合里的旧点
    再灌新的），不 upsert 了事 —— 只 upsert 会把旧包的点留在库里。
    deadline（epoch 秒）为超时上限：分批 embedding 期间协作式检查，超时抛
    TimeoutError（已写入的点保持全量替换语义，重跑幂等）。
    """
    if vector_store is None or not vector_store.available():
        raise RuntimeError("向量库不可用，无法重建索引")

    vectors: list[list[float]] = []
    import math
    texts = [c.text for c in chunks]
    for i in range(0, len(texts), _EMBED_BATCH):
        if deadline is not None and time.monotonic() > deadline:
            raise TimeoutError("索引重建超过时间上限")
        batch = texts[i : i + _EMBED_BATCH]
        embedded = provider.embed(batch)
        if len(embedded) != len(batch):
            raise ValueError('Embedding batch count differs from requested texts')
        vectors.extend(embedded)
    if vectors:
        dim = len(vectors[0])
    else:
        dim = len(provider.embed([""])[0])
    if dim <= 0 or any(len(v) != dim or any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in v) for v in vectors):
        raise ValueError('Embedding vectors must have a consistent, finite dimension')
    if deadline is not None and time.monotonic() > deadline:
        raise TimeoutError('Index preparation timed out before writing')
    vector_store.ensure_collection(dim=dim)
    points = [
        (_vector_key(c), vec, {"doc_id": c.doc_id, "version_id": c.version_id, "chunk_id": c.chunk_id})
        for c, vec in zip(chunks, vectors)
    ]
    if hasattr(vector_store, "replace_all"):
        vector_store.replace_all(points)
    else:  # 兼容只支持 upsert 的旧 store：先删已知旧点再写
        vector_store.upsert(points)
    vector_store.versioned_keys = True
    count = vector_store.count()
    if count != len(points):
        raise ValueError('Index point count could not be verified')
    return {"chunks": len(points), "points": count}


def ensure_index(
    *,
    docs: Sequence[Any],
    chunks: Sequence[Any],
    provider: EmbeddingProvider,
    vector_store: Any,
    runtime: Any,
    pack_id: str,
    chunking_fp: str,
    timeout_seconds: float = 120.0,
    force: bool = False,
) -> dict[str, Any]:
    """启动自愈/手动重建的统一入口。

    自愈条件：存档指纹 ≠ 当前指纹 **或** 点数 ≠ 块数 → 全量重建一次；
    一致则跳过（不得每次启动都重建）。失败记录 last_error 并返回，
    **不抛** —— 启动不被阻断，问答门禁继续 fail-loud。
    """
    fp = compute_index_fingerprint(
        pack_id=pack_id,
        docs=docs,
        chunking_fp=chunking_fp,
        embedding_profile=str(getattr(provider, "profile_id", "") or ""),
    )
    stored = runtime.get(INDEX_FINGERPRINT_KEY) if runtime is not None else None
    points: int | None = None
    if vector_store is not None:
        try:
            points = vector_store.count()
        except Exception:  # noqa: BLE001 — 测不到不等于 0
            points = None
    consistent = bool(stored) and stored == fp and points == len(chunks)
    if consistent and not force:
        return {
            "rebuilt": False,
            "reason": "fingerprint_match",
            "fingerprint": fp,
            "chunks": len(chunks),
            "points": points,
            "last_error": runtime.get(INDEX_LAST_ERROR_KEY) if runtime is not None else None,
        }

    if points is None and not force:
        return {'rebuilt': False, 'reason': 'point_count_unknown', 'points': None,
                'chunks': len(chunks), 'fingerprint': fp}
    if getattr(vector_store, 'read_only', False):
        return {'rebuilt': False, 'reason': 'readonly_index_requires_candidate', 'points': points,
                'chunks': len(chunks), 'fingerprint': fp}

    started = time.perf_counter()
    try:
        res = rebuild_vector_index(
            chunks,
            provider,
            vector_store,
            deadline=time.monotonic() + max(float(timeout_seconds), 1.0),
        )
    except Exception as exc:  # noqa: BLE001 — 失败如实记录，不阻断调用方
        duration = round((time.perf_counter() - started) * 1000.0, 3)
        message = f"{type(exc).__name__}: index rebuild failed; inspect the index diagnostics"
        if runtime is not None:
            runtime.set(INDEX_LAST_ERROR_KEY, message, updated_by="index-self-heal")
        return {
            "rebuilt": False,
            "reason": "rebuild_failed",
            "fingerprint": fp,
            "chunks": len(chunks),
            "points": points,
            "duration_ms": duration,
            "last_error": message,
        }

    duration = round((time.perf_counter() - started) * 1000.0, 3)
    if runtime is not None:
        runtime.set(INDEX_FINGERPRINT_KEY, fp, updated_by="index-self-heal")
        runtime.clear(INDEX_LAST_ERROR_KEY)
        runtime.set(
            INDEX_COUNTS_KEY,
            json.dumps({"chunks": res["chunks"], "points": res["points"]}, sort_keys=True),
            updated_by="index-self-heal",
        )
        runtime.set(
            INDEX_LAST_BUILT_KEY,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            updated_by="index-self-heal",
        )
    return {
        "rebuilt": True,
        "reason": "fingerprint_changed" if stored != fp else "count_mismatch",
        "fingerprint": fp,
        "chunks": res["chunks"],
        "points": res["points"],
        "duration_ms": duration,
        "last_error": None,
    }


def index_status(*, chunks: Sequence[Any], vector_store: Any, runtime: Any, fingerprint: str) -> dict[str, Any]:
    """索引一致性视图：当前指纹/存档指纹/点块数/last_error（无敏感内容）。"""
    points: int | None = None
    if vector_store is not None:
        try:
            points = vector_store.count()
        except Exception:  # noqa: BLE001
            points = None
    stored = runtime.get(INDEX_FINGERPRINT_KEY) if runtime is not None else None
    last_error = (runtime.get(INDEX_LAST_ERROR_KEY) if runtime is not None else None) or None
    try:
        startup = json.loads(runtime.get('knowledge.index.startup_status') or '{}') if runtime else {}
    except (ValueError, TypeError):
        startup = {}
    return {
        "fingerprint": fingerprint,
        "stored_fingerprint": stored,
        "consistent": bool(stored) and stored == fingerprint and points == len(chunks),
        "chunks": len(chunks),
        "points": points,
        "last_error": last_error,
        "last_built_at": (runtime.get(INDEX_LAST_BUILT_KEY) if runtime is not None else None) or None,
        "startup_observation": startup,
    }


def build_index_material(corpus_dir: Any, *, runtime: Any = None) -> dict[str, Any]:
    """收集索引材料：docs + 当前切片策略产出的 chunks + chunking 指纹 + 包标识。"""
    from pathlib import Path

    from .chunking_config import (
        chunking_fingerprint,
        effective_chunking,
        load_chunking_config,
        strategy_view,
    )
    from .corpus import load_corpus
    from .splitters import chunk_by_strategy

    docs = load_corpus(corpus_dir)
    if runtime is not None:
        strategy_id, strategy = effective_chunking(runtime)
    else:
        cfg = load_chunking_config()
        strategy_id, strategy = cfg.default_strategy, cfg.default
    chunks = [c for doc in docs for c in chunk_by_strategy(doc, strategy)]
    chunking_fp = chunking_fingerprint(
        {"strategy": strategy_id, "params": strategy_view(strategy)}
    )
    return {
        "docs": docs,
        "chunks": chunks,
        "chunking_fp": chunking_fp,
        "pack_id": str(Path(corpus_dir).resolve()),
    }


def _app_corpus_dir(app: Any) -> Any:
    """与 api.knowledge._corpus_dir 同优先级：发布快照 > app.state.corpus_dir > 默认。"""
    from pathlib import Path

    from ..core.assets import corpus_dir as default_corpus_dir

    pub = getattr(app.state, "publication_store", None)
    if pub is not None:
        active = Path(pub.active_dir)
        if active.is_dir() and any(active.glob("*.md")):
            return active
    override = getattr(app.state, "corpus_dir", None)
    return Path(override) if override else default_corpus_dir()


def startup_index_self_heal(app: Any, runtime: Any) -> dict[str, Any] | None:
    """启动自愈（H5）：索引指纹不一致或点数不匹配 → 重建一次。

    * 一致则跳过（不得每次启动都重建）；
    * 有超时上限（AIYYKF_INDEX_REBUILD_TIMEOUT_SECONDS，默认 120s）；
    * 失败**不阻断启动**，只记 last_error（问答门禁继续 fail-loud）。
    """
    import logging
    import os

    log = logging.getLogger("aiyykf.knowledge.index")
    from .publication_index import snapshot_marker, published_vector_store
    marker = snapshot_marker(app)
    previous_marker = marker
    if getattr(app.state, 'knowledge_local_only', False) or (marker and marker['mode']=='local'):
        return {'rebuilt': False, 'reason': 'explicit_local_search'}
    try:
        from ..core.runtime_config import resolve_embedding_settings
        from .embeddings import get_embedding_provider

        provider = get_embedding_provider(settings=resolve_embedding_settings(runtime))
        vector_store = getattr(app.state, "vector_store", None)
        if marker:
            vector_store = published_vector_store(app)
        if vector_store is None:
            host = os.environ.get("AIYYKF_QDRANT_HOST") or "127.0.0.1"
            port = int(os.environ.get("AIYYKF_QDRANT_PORT") or "6333")
            stored_selector = runtime.get('maintenance.embedding_index')
            try:
                stored_selector = json.loads(stored_selector) if stored_selector else None
            except (TypeError, ValueError):
                stored_selector = None
            if isinstance(stored_selector, dict) and stored_selector.get('mode') == 'vector' and stored_selector.get('collection'):
                candidate = QdrantVectorStore(host=host, port=port, collection=stored_selector['collection'])
                candidate.read_only = True
                candidate.embedding_profile = stored_selector.get('embedding_profile', '')
                candidate.versioned_keys = stored_selector.get('vector_key_schema') == 'document_version'
                previous_marker = stored_selector
            else:
                candidate = QdrantVectorStore(host=host, port=port)
            vector_store = candidate
        material = build_index_material(_app_corpus_dir(app), runtime=runtime)
        timeout = float(os.environ.get("AIYYKF_INDEX_REBUILD_TIMEOUT_SECONDS") or 120)
        if isinstance(vector_store, QdrantVectorStore):
            from .startup_repair import repair_startup_index
            return repair_startup_index(app, runtime, provider, vector_store, material, previous_marker)
        result = ensure_index(
            docs=material["docs"],
            chunks=material["chunks"],
            provider=provider,
            vector_store=vector_store,
            runtime=runtime,
            pack_id=material["pack_id"],
            chunking_fp=material["chunking_fp"],
            timeout_seconds=timeout,
        )
        if result.get("rebuilt"):
            log.info(
                "knowledge index rebuilt: chunks=%s points=%s duration_ms=%s",
                result.get("chunks"),
                result.get("points"),
                result.get("duration_ms"),
            )
        elif result.get("reason") == "rebuild_failed":
            log.warning("knowledge index rebuild failed: %s", result.get("last_error"))
        elif result.get('reason') == 'fingerprint_match':
            log.info("knowledge index up-to-date (fingerprint match), skipped")
        else:
            log.warning('knowledge index not rebuilt: reason=%s', result.get('reason'))
        return result
    except Exception as exc:  # noqa: BLE001 — 启动不被知识索引阻断
        message = f"{type(exc).__name__}: index startup check failed; inspect the index diagnostics"
        try:
            runtime.set(INDEX_LAST_ERROR_KEY, message, updated_by="index-self-heal")
        except Exception:  # noqa: BLE001
            pass
        log.warning("knowledge index self-heal aborted: %s", message)
        return None


