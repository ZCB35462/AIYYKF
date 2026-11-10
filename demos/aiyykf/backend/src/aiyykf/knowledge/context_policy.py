"""P7-A：上下文策略（只读常量 + 候选存储）。

定义知识应答的上下文装配策略：layers（装配层次）/ token_budget（总预算）/
dedupe（重复内容去重）/ per_doc_cap（单文档条目上限）。

**这是描述性常量 + 配置管道**：现行 packing 行为不变（消费接线是后续任务），
默认值只做管理视图与候选发布之用；发布才生效、失败不替换活动版本（K03 语义）。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

__all__ = [
    "LAYERS",
    "ContextPolicy",
    "DEFAULT_CONTEXT_POLICY",
    "validate_context_policy",
    "context_fingerprint",
    "save_context_candidate",
    "load_context_candidate",
    "active_context_release",
    "publish_context_release",
    "previous_context_release",
    "rollback_context_release",
    "effective_context",
]

#: 允许的装配层次（顺序即装配顺序；只读常量）
LAYERS: tuple[str, ...] = ("retrieved", "history", "constraints", "fewshot")

_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")


def estimate_tokens(text: str) -> float:
    """P9-A/F1-B：token 预算的确定性估算（纯函数，无随机、无外部依赖）。

    规则（按字计，逐字符累加）：
      * CJK 表意文字（含扩展 A）≈ 1 token/字；
      * 其余（拉丁/数字等 ≈ 4 字符/token，即 0.25/字符）；
      * 标点与空白按 0.25/字符折算（含全角标点 —— 不按 1 token 计）。

    0.25/1.0 均为二进制精确小数，输出确定可复现；追加任意字符估算值
    严格递增（单调性）。
    """
    total = 0.0
    for ch in text:
        total += 1.0 if _CJK_CHAR_RE.match(ch) else 0.25
    return total

CONTEXT_CANDIDATE_KEY = "knowledge.context.candidate"
CONTEXT_RELEASE_KEY = "knowledge.context.release"


@dataclass(frozen=True)
class ContextPolicy:
    #: 装配层次（顺序即装配顺序）。fewshot 默认关闭 —— 现行打包不注入示例。
    layers: tuple[str, ...] = ("retrieved", "history", "constraints")
    #: 现行打包上下文远小于该预算 —— 默认不截断。
    token_budget: int = 3800
    #: P9-A：默认值必须**描述现行行为**（未发布 = 现状一键不差）。
    #: 现行打包不去重（同文档同内容块可并存），故默认 False；
    #: 发布 dedupe=true 才按内容哈希去重。原默认 True/4 与打包常量
    #: （每文档 2 块、无去重）不一致，接线即行为漂移，已改。
    dedupe: bool = False
    per_doc_cap: int = 2

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["layers"] = list(self.layers)
        return out


#: 描述现行装配的默认策略（未发布任何版本时即此值）
DEFAULT_CONTEXT_POLICY = ContextPolicy()

_ALLOWED_KEYS = frozenset({"layers", "token_budget", "dedupe", "per_doc_cap"})


def validate_context_policy(raw: Any) -> ContextPolicy:
    """校验策略对象；未知键/非法值 → ValueError（API 层落 400）。"""
    if not isinstance(raw, dict):
        raise ValueError("context 配置必须是对象")
    unknown = set(raw) - _ALLOWED_KEYS
    if unknown:
        raise ValueError(f"未知配置键: {sorted(unknown)}（允许: {sorted(_ALLOWED_KEYS)}）")
    base = DEFAULT_CONTEXT_POLICY.as_dict()
    layers = raw.get("layers", list(base["layers"]))
    if (
        not isinstance(layers, (list, tuple))
        or not layers
        or any(not isinstance(x, str) or x not in LAYERS for x in layers)
    ):
        raise ValueError(f"layers 必须是非空的已知层次列表（可用: {list(LAYERS)}）")
    if len(set(layers)) != len(layers):
        raise ValueError("layers 不允许重复")
    budget = raw.get("token_budget", base["token_budget"])
    if not isinstance(budget, int) or isinstance(budget, bool) or not (200 <= budget <= 32000):
        raise ValueError("token_budget 必须是 200..32000 的整数")
    dedupe = raw.get("dedupe", base["dedupe"])
    if not isinstance(dedupe, bool):
        raise ValueError("dedupe 必须是布尔值")
    cap = raw.get("per_doc_cap", base["per_doc_cap"])
    if not isinstance(cap, int) or isinstance(cap, bool) or not (1 <= cap <= 50):
        raise ValueError("per_doc_cap 必须是 1..50 的整数")
    return ContextPolicy(
        layers=tuple(str(x) for x in layers),
        token_budget=budget,
        dedupe=dedupe,
        per_doc_cap=cap,
    )


def context_fingerprint(policy: Any) -> str:
    import hashlib
    import json

    data = policy.as_dict() if isinstance(policy, ContextPolicy) else dict(policy)
    return hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]


def save_context_candidate(runtime: Any, overrides: Any, *, updated_by: str = "") -> dict[str, Any]:
    """保存候选 —— 只写候选键，绝不改变活动配置。"""
    import json

    policy = validate_context_policy(overrides)
    runtime.set(
        CONTEXT_CANDIDATE_KEY,
        json.dumps(policy.as_dict(), ensure_ascii=False, sort_keys=True),
        updated_by=updated_by,
    )
    return {"config": policy.as_dict(), "fingerprint": context_fingerprint(policy), "effective": False}


def load_context_candidate(runtime: Any) -> dict[str, Any] | None:
    import json

    raw = runtime.get(CONTEXT_CANDIDATE_KEY)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return dict(data) if isinstance(data, dict) else None


def _release_state(runtime: Any) -> dict[str, Any]:
    import json

    raw = runtime.get(CONTEXT_RELEASE_KEY)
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


def _write_release_state(runtime: Any, state: dict[str, Any], *, updated_by: str = "") -> None:
    import json

    runtime.set(
        CONTEXT_RELEASE_KEY,
        json.dumps(state, ensure_ascii=False, sort_keys=True),
        updated_by=updated_by,
    )


def active_context_release(runtime: Any) -> dict[str, Any] | None:
    return _release_state(runtime).get("active")


def publish_context_release(
    runtime: Any, config: Any, *, release_id: str, released_by: str
) -> dict[str, Any]:
    """发布已验证的候选。先验证后写入 —— 验证失败不替换活动版本。"""
    from datetime import datetime, timezone

    policy = validate_context_policy(config)  # 失败在这里抛，活动版本不动
    release = {
        "fingerprint": context_fingerprint(policy),
        "config": policy.as_dict(),
        "release_id": release_id,
        "released_by": released_by,
        "released_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    state = _release_state(runtime)
    state["history"] = state["history"] + [release]
    state["active"] = release
    _write_release_state(runtime, state, updated_by=released_by)
    return release


def previous_context_release(runtime: Any) -> dict[str, Any] | None:
    history = _release_state(runtime)["history"]
    return dict(history[-2]) if len(history) >= 2 else None


def rollback_context_release(runtime: Any) -> dict[str, Any] | None:
    """回滚到上一次发布；返回新的活动发布（无上一版 → None 即冻结基线）。"""
    state = _release_state(runtime)
    history = state["history"]
    if history:
        history = history[:-1]
    active = dict(history[-1]) if history else None
    state["history"] = history
    state["active"] = active
    _write_release_state(runtime, state)
    return active


def effective_context(runtime: Any = None) -> ContextPolicy:
    """生效策略：已发布版本 > 默认（未发布 = 现行行为描述，不变）。"""
    if runtime is None:
        return DEFAULT_CONTEXT_POLICY
    active = active_context_release(runtime)
    if not active:
        return DEFAULT_CONTEXT_POLICY
    try:
        return validate_context_policy(active.get("config") or {})
    except ValueError:
        return DEFAULT_CONTEXT_POLICY
