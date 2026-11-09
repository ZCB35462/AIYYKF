"""K03: 检索 profile 的唯一解析点与发布记录（候选→验证→发布）。

Why this module exists
----------------------
admin_settings 的 retrieval_config 键一直「只写未读」：页面保存了配置，
问答/体检/评测各用各的默认值（路由、环境、函数默认三处各自覆盖），
保存的配置从未真正生效 —— 「改了参数」和「排序变了」之间没有连线。

K03 的规矩（计划 14 Task K03）：

* 候选不生效：保存只是候选（CANDIDATE_KEY），任何候选都不得改变排序；
* 发布才生效：只有发布记录（RELEASE_KEY）能让配置进入解析，且记录的
  指纹必须与配置内容一致（指纹绑死配置，防「发布的是 A、生效的是 B」）；
* 旧保存值不自动启用：接线前就躺在 runtime_config 里的旧值一律先当
  候选 —— 验证 → 显式发布之后才生效，禁止首次接线就自动改排序；
* 一个权威：解析结果是问答/体检/评测的唯一来源（resolve_retrieval_profile）；
* 诚实标注：显式 E0 或 hash-v1 标「演示非语义」；未配生产级 embedding
  就不宣称 bge-m3/语义检索生效 —— 配置声明的 embedding 与实际生效不一致时
  如实出注记并按实际执行；
* 治理复用：发布/回滚走 core/releases.py（验证证据 + revision CAS），
  本模块只负责持久化记录与解析。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Mapping

from ..knowledge.pipeline import PROFILE_E0, RetrievalProfile

__all__ = [
    "CANDIDATE_KEY",
    "RELEASE_KEY",
    "RELEASE_SUITE_ID",
    "BASELINE_PROFILE_ID",
    "BASELINE_FINGERPRINT",
    "RetrievalRelease",
    "ResolvedRetrievalProfile",
    "config_fingerprint",
    "save_candidate",
    "load_candidate",
    "load_retrieval_release_state",
    "active_retrieval_release",
    "publish_retrieval_release",
    "rollback_retrieval_release",
    "previous_retrieval_release",
    "resolve_retrieval_profile",
]

#: 候选键 —— 沿用 admin_settings 的旧键：旧保存值天然是「候选」，
#: 这正是「旧保存值不得首次接线自动生效」的实现位置。
CANDIDATE_KEY = "retrieval_config"

#: 发布记录键 —— 唯一能让检索配置生效的东西。
RELEASE_KEY = "retrieval_config_release"

#: 发布前回归门禁证据的 suite 标识。
RELEASE_SUITE_ID = "retrieval-switch-gate"

#: 冻结的真实基线（修复前的实际行为）：E0-bm25，bigram + k1=1.5 + b=0.75，
#: rrf_k=60，rrf 融合。改动基线 = 改动所有历史评测的对照，必须显式改这里。
BASELINE_PROFILE_ID = PROFILE_E0.profile_id
BASELINE_FINGERPRINT = PROFILE_E0.param_fingerprint


@dataclass(frozen=True)
class RetrievalRelease:
    """一次检索配置发布记录（持久化 + 进程内活动态）。"""

    fingerprint: str
    config: dict[str, Any]
    release_id: str
    released_by: str
    released_at: str

    @property
    def profile(self) -> RetrievalProfile:
        from ..improvement.retrieval_switch import profile_from_overrides

        return profile_from_overrides(dict(self.config))

    def as_dict(self) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "config": dict(self.config),
            "release_id": self.release_id,
            "released_by": self.released_by,
            "released_at": self.released_at,
        }


@dataclass(frozen=True)
class ResolvedRetrievalProfile:
    """一次请求真正执行的检索 profile —— 参数、指纹与诚实标注。"""

    profile: RetrievalProfile
    profile_id: str
    fingerprint: str
    embedding: str | None
    rerank: str | None
    fusion: str
    source: str  # "baseline" | "release"
    release_id: str | None = None
    demo_non_semantic: bool = False
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "fingerprint": self.fingerprint,
            "embedding": self.embedding,
            "rerank": self.rerank,
            "fusion": self.fusion,
            "source": self.source,
            "release_id": self.release_id,
            "demo_non_semantic": self.demo_non_semantic,
            "notes": list(self.notes),
        }


def config_fingerprint(overrides: Mapping[str, Any]) -> str:
    """候选配置的发布身份 = 其 profile 的参数指纹（未知键在此报错）。"""
    from ..improvement.retrieval_switch import profile_from_overrides

    return profile_from_overrides(dict(overrides)).param_fingerprint


# --- 候选（保存不生效） -----------------------------------------------------


def save_candidate(
    runtime: Any, overrides: Mapping[str, Any], *, updated_by: str = ""
) -> dict[str, Any]:
    """把配置存为候选 —— 只写候选键，绝不改变当前排序。"""
    config = dict(overrides)
    fingerprint = config_fingerprint(config)  # 未知键直接拒绝
    runtime.set(
        CANDIDATE_KEY,
        json.dumps(config, ensure_ascii=False, sort_keys=True),
        updated_by=updated_by,
    )
    return {"config": config, "fingerprint": fingerprint, "effective": False}


def load_candidate(runtime: Any) -> dict[str, Any] | None:
    raw = runtime.get(CANDIDATE_KEY)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return dict(data) if isinstance(data, dict) else None


# --- 发布记录（持久化 + 进程内活动态） --------------------------------------

#: 进程内活动发布（answer/procedure/eval 的快速读取点）。
#: 它只是持久化记录的镜像 —— 重启后由 load_retrieval_release_state 恢复，
#: 所以「重启一致」由持久化保证，而不是靠这个全局变量。
_ACTIVE: RetrievalRelease | None = None


def active_retrieval_release() -> RetrievalRelease | None:
    return _ACTIVE


def _state(runtime: Any) -> dict[str, Any]:
    raw = runtime.get(RELEASE_KEY)
    if not raw:
        return {"active": None, "history": []}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {"active": None, "history": []}
    if not isinstance(data, dict):
        return {"active": None, "history": []}
    history = [dict(h) for h in (data.get("history") or []) if isinstance(h, dict)]
    active = data.get("active")
    return {
        "active": dict(active) if isinstance(active, dict) else None,
        "history": history,
    }


def _write_state(runtime: Any, state: dict[str, Any], *, updated_by: str = "") -> None:
    runtime.set(
        RELEASE_KEY,
        json.dumps(state, ensure_ascii=False, sort_keys=True),
        updated_by=updated_by,
    )


def load_retrieval_release_state(runtime: Any) -> RetrievalRelease | None:
    """从持久化记录恢复活动发布（重启路径）。返回恢复出的活动发布。"""
    global _ACTIVE
    active = _state(runtime).get("active")
    _ACTIVE = RetrievalRelease(**active) if active else None
    return _ACTIVE


def publish_retrieval_release(
    runtime: Any,
    config: Mapping[str, Any],
    *,
    release_id: str,
    released_by: str,
) -> RetrievalRelease:
    """发布一个已验证的候选：写发布记录并置为活动。

    调用方（api/admin_settings）负责先过回归门禁与发布服务治理；
    这里只保证：指纹 = 配置内容，记录可回滚、可重启恢复。
    """
    global _ACTIVE
    cfg = dict(config)
    release = RetrievalRelease(
        fingerprint=config_fingerprint(cfg),
        config=cfg,
        release_id=release_id,
        released_by=released_by,
        released_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    state = _state(runtime)
    state["history"] = state["history"] + [release.as_dict()]
    state["active"] = release.as_dict()
    _write_state(runtime, state, updated_by=released_by)
    _ACTIVE = release
    return release


def previous_retrieval_release(runtime: Any) -> RetrievalRelease | None:
    """回滚目标 = 上一次发布（历史为空 → None，即冻结基线）。"""
    history = _state(runtime)["history"]
    if len(history) >= 2:
        return RetrievalRelease(**history[-2])
    return None


def rollback_retrieval_release(runtime: Any) -> RetrievalRelease | None:
    """回滚到上一次发布（历史为空则回到冻结基线）。返回新的活动发布。"""
    global _ACTIVE
    state = _state(runtime)
    history = state["history"]
    if history:
        history = history[:-1]
    active = history[-1] if history else None
    state["history"] = history
    state["active"] = active
    _write_state(runtime, state)
    _ACTIVE = RetrievalRelease(**active) if active else None
    return _ACTIVE


# --- 唯一解析点 -------------------------------------------------------------


def resolve_retrieval_profile(
    active_release: RetrievalRelease | None,
    ctx: Any = None,
    *,
    embedding_provider: Any = None,
) -> ResolvedRetrievalProfile:
    """解析本次请求真正执行的检索 profile（问答/体检/评测共用）。

    规则（顺序即优先级）：

    1. 请求带发布绑定（ctx.release_id）而它不是活动发布 → 失败关闭到基线；
    2. 有活动发布 → 发布配置是参数权威；无发布 → 冻结基线 E0-bm25
       （生产级 embedding 时升级 E2 —— 保持既有行为）；
    3. 配置声明 dense 模式但没有生产级 embedding → 回落词法检索并如实注记，
       不宣称配置里写的 bge-m3/语义检索生效；
    4. 显式 E0 或 hash-v1 → demo_non_semantic=True（演示非语义）。
    """
    notes: list[str] = []
    requested = getattr(ctx, "release_id", None) if ctx is not None else None
    if requested and (active_release is None or active_release.release_id != requested):
        notes.append(
            f"请求绑定的发布 {requested} 不是当前活动发布，按冻结基线执行（失败关闭）"
        )
        active_release = None

    production = bool(getattr(embedding_provider, "production_quality", False))
    emb_id = (
        getattr(embedding_provider, "profile_id", None)
        if embedding_provider is not None
        else None
    )

    if active_release is not None:
        profile = active_release.profile
        source = "release"
        release_id: str | None = active_release.release_id
    else:
        profile = (
            RetrievalProfile(mode="E2", embedding_profile=emb_id)
            if production
            else PROFILE_E0
        )
        source = "baseline"
        release_id = None

    if profile.mode in ("E1", "E2", "E3"):
        if not production:
            notes.append(
                f"配置声明 {profile.mode}"
                + (
                    f"（embedding={profile.embedding_profile}）"
                    if profile.embedding_profile
                    else ""
                )
                + "，但未配置生产级 embedding —— 按词法检索（E0）执行，不宣称语义检索生效"
            )
            profile = replace(
                profile, mode="E0", embedding_profile=None, rerank_profile=None
            )
        elif (
            profile.embedding_profile
            and emb_id
            and profile.embedding_profile != emb_id
        ):
            notes.append(
                f"配置声明 embedding={profile.embedding_profile}，实际生效 {emb_id}（按实际执行）"
            )
            profile = replace(profile, embedding_profile=emb_id)

    demo_non_semantic = profile.mode == "E0" or profile.embedding_profile in (
        None,
        "hash-v1",
    )
    return ResolvedRetrievalProfile(
        profile=profile,
        profile_id=profile.profile_id,
        fingerprint=profile.param_fingerprint,
        embedding=None if profile.mode == "E0" else profile.embedding_profile,
        rerank=profile.rerank_profile,
        fusion=profile.fusion,
        source=source,
        release_id=release_id,
        demo_non_semantic=demo_non_semantic,
        notes=tuple(notes),
    )
