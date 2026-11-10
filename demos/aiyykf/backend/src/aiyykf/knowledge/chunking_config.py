"""T51: 切片策略配置加载 —— `max_chars` 全局只有这一处定义。

**原来有两处**：`answer.py` 的 360 与 `splitters.py` 的 400。
两处不一致意味着"改了参数没生效"或"生效了但不是你改的那个"。

现在：策略配置在 `assets/chunking/strategies-v1.yaml`，
代码里**不再出现第二个 max_chars 字面量**（有测试断言）。

"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from .splitters import ChunkStrategy


def _asset_path() -> Path:
    from ..core.assets import resolve_asset_dir

    return resolve_asset_dir("chunking", "strategies-v1.yaml")


@dataclass(frozen=True)
class ChunkingConfig:
    """整份策略配置。"""

    version: int
    default_strategy: str
    strategies: dict[str, ChunkStrategy]

    def get(self, strategy_id: str) -> ChunkStrategy:
        if strategy_id not in self.strategies:
            raise KeyError(
                f"unknown chunking strategy: {strategy_id} "
                f"(known: {sorted(self.strategies)})"
            )
        return self.strategies[strategy_id]

    @property
    def default(self) -> ChunkStrategy:
        return self.get(self.default_strategy)

    def enabled_ids(self) -> list[str]:
        return [sid for sid, s in self.strategies.items() if s.enabled]


def _parse_hierarchy(raw: Any) -> tuple[int, ...]:
    """层级可以写成 `h1/h2/h3` 或 `1/2/3` —— 配置里两种都常见。"""
    if isinstance(raw, (int, str)):
        raw = (raw,)
    out: list[int] = []
    for x in raw or ():
        s = str(x).strip().lower()
        if s.startswith("h") and s[1:].isdigit():
            s = s[1:]
        out.append(int(s))
    return tuple(out)


def _to_strategy(raw: dict[str, Any]) -> ChunkStrategy:
    return ChunkStrategy(
        id=str(raw["id"]),
        kind=str(raw["kind"]),
        max_chars=int(raw.get("max_chars", 400)),
        overlap=int(raw.get("overlap", 0)),
        keep_heading_path=bool(raw.get("keep_heading_path", False)),
        hierarchy=_parse_hierarchy(raw.get("hierarchy", (1, 2, 3))),
        header_with_rows=bool(raw.get("header_with_rows", True)),
        pattern=str(raw.get("pattern", "")),
        enabled=bool(raw.get("enabled", True)),
        breakpoint_threshold=float(raw.get("breakpoint_threshold", 0.75)),
        exclude_headings=tuple(str(x) for x in raw.get("exclude_headings", ())),
        note=str(raw.get("note", "")),
    )


@lru_cache(maxsize=1)
def load_chunking_config(path: Path | str | None = None) -> ChunkingConfig:
    """加载策略配置。找不到文件就报错 —— 不静默用默认值。"""
    p = Path(path) if path is not None else _asset_path()
    if not p.exists():
        raise FileNotFoundError(f"chunking config not found: {p}")
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    strategies = {
        str(s["id"]): _to_strategy(s) for s in raw.get("strategies", [])
    }
    default = str(raw.get("default_strategy", ""))
    if default and default not in strategies:
        raise ValueError(f"default_strategy not in strategies: {default}")
    return ChunkingConfig(
        version=int(raw.get("version", 1)),
        default_strategy=default,
        strategies=strategies,
    )


# ---------------------------------------------------------------------------
# P7-A：切片配置的候选/发布/回滚（K03 语义）——
# 保存=候选（不生效）；publish 才生效；发布失败不替换活动版本。
# 活动配置 = 已发布覆盖（按字段落到资产策略上），无发布时 = 资产默认（线上行为不变）。
# ---------------------------------------------------------------------------

CHUNKING_CANDIDATE_KEY = "knowledge.chunking.candidate"
CHUNKING_RELEASE_KEY = "knowledge.chunking.release"

#: 允许的调参字段（其余字段随资产策略走，不允许经 API 改写）
ALLOWED_PARAM_KEYS = ("max_chars", "overlap", "keep_heading_path", "enabled")


def chunking_fingerprint(config: "dict[str, Any]") -> str:
    import hashlib
    import json as _json

    return hashlib.sha256(
        _json.dumps(config, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]


def strategy_view(strategy: ChunkStrategy) -> dict[str, Any]:
    return {
        "id": strategy.id,
        "kind": strategy.kind,
        "max_chars": strategy.max_chars,
        "overlap": strategy.overlap,
        "keep_heading_path": strategy.keep_heading_path,
        "enabled": strategy.enabled,
    }


def strategies_available() -> list[dict[str, Any]]:
    cfg = load_chunking_config()
    return [strategy_view(s) for s in cfg.strategies.values()]


def validate_chunking_overrides(raw: Any) -> dict[str, Any]:
    """校验候选配置；未知键/未知策略/非法值 → ValueError（API 层落 400）。"""
    if not isinstance(raw, dict):
        raise ValueError("chunking 配置必须是对象")
    unknown = set(raw) - {"strategy", "params"}
    if unknown:
        raise ValueError(f"未知配置键: {sorted(unknown)}")
    strategy_id = raw.get("strategy")
    if not isinstance(strategy_id, str) or not strategy_id:
        raise ValueError("strategy 必须是非空字符串")
    cfg = load_chunking_config()
    if strategy_id not in cfg.strategies:
        raise ValueError(f"未知切片策略: {strategy_id}（可用: {sorted(cfg.strategies)}）")
    params = raw.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError("params 必须是对象")
    bad = set(params) - set(ALLOWED_PARAM_KEYS)
    if bad:
        raise ValueError(f"未知参数: {sorted(bad)}（允许: {sorted(ALLOWED_PARAM_KEYS)}）")
    for key in ("max_chars", "overlap"):
        if key in params:
            if not isinstance(params[key], int) or params[key] <= 0:
                raise ValueError(f"{key} 必须是正整数")
    for key in ("keep_heading_path", "enabled"):
        if key in params and not isinstance(params[key], bool):
            raise ValueError(f"{key} 必须是布尔值")
    return {
        "strategy": strategy_id,
        "params": {k: params[k] for k in ALLOWED_PARAM_KEYS if k in params},
    }


def save_chunking_candidate(
    runtime: Any, overrides: Any, *, updated_by: str = ""
) -> dict[str, Any]:
    """保存候选 —— 只写候选键，绝不改变活动配置。"""
    import json as _json

    config = validate_chunking_overrides(overrides)
    runtime.set(
        CHUNKING_CANDIDATE_KEY,
        _json.dumps(config, ensure_ascii=False, sort_keys=True),
        updated_by=updated_by,
    )
    return {"config": config, "fingerprint": chunking_fingerprint(config), "effective": False}


def load_chunking_candidate(runtime: Any) -> dict[str, Any] | None:
    import json as _json

    raw = runtime.get(CHUNKING_CANDIDATE_KEY)
    if not raw:
        return None
    try:
        data = _json.loads(raw)
    except (TypeError, ValueError):
        return None
    return dict(data) if isinstance(data, dict) else None


def _release_state(runtime: Any) -> dict[str, Any]:
    import json as _json

    raw = runtime.get(CHUNKING_RELEASE_KEY)
    if not raw:
        return {"active": None, "history": []}
    try:
        data = _json.loads(raw)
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
    import json as _json

    runtime.set(
        CHUNKING_RELEASE_KEY,
        _json.dumps(state, ensure_ascii=False, sort_keys=True),
        updated_by=updated_by,
    )


def active_chunking_release(runtime: Any) -> dict[str, Any] | None:
    return _release_state(runtime).get("active")


def publish_chunking_release(
    runtime: Any, config: Any, *, release_id: str, released_by: str
) -> dict[str, Any]:
    """发布已验证的候选。**先验证后写入** —— 验证失败不替换活动版本。"""
    from datetime import datetime, timezone

    cfg = validate_chunking_overrides(config)  # 失败在这里抛，活动版本不动
    release = {
        "fingerprint": chunking_fingerprint(cfg),
        "config": cfg,
        "release_id": release_id,
        "released_by": released_by,
        "released_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    state = _release_state(runtime)
    state["history"] = state["history"] + [release]
    state["active"] = release
    _write_release_state(runtime, state, updated_by=released_by)
    return release


def previous_chunking_release(runtime: Any) -> dict[str, Any] | None:
    history = _release_state(runtime)["history"]
    return dict(history[-2]) if len(history) >= 2 else None


def rollback_chunking_release(runtime: Any) -> dict[str, Any] | None:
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


def effective_chunking(runtime: Any = None) -> tuple[str, ChunkStrategy]:
    """生效配置：已发布覆盖按字段落到资产策略上；无发布 = 资产默认（线上行为不变）。"""
    from dataclasses import replace

    cfg = load_chunking_config()
    active = active_chunking_release(runtime) if runtime is not None else None
    if not active:
        return cfg.default_strategy, cfg.default
    config = active.get("config") or {}
    strategy = cfg.get(str(config.get("strategy") or cfg.default_strategy))
    params = config.get("params") or {}
    if params:
        strategy = replace(strategy, **params)
    return strategy.id, strategy


def chunking_metrics(strategy: ChunkStrategy, *, corpus: Any = None) -> dict[str, Any]:
    """切片规模指标：chunk 数 / 平均长度 / 过长块（> max_chars）。纯文本计算，无模型。"""
    from ..core.assets import corpus_dir
    from .corpus import load_corpus
    from .splitters import chunk_by_strategy

    docs = corpus if corpus is not None else load_corpus(corpus_dir())
    total = 0
    lengths: list[int] = []
    overlong = 0
    for doc in docs:
        for chunk in chunk_by_strategy(doc, strategy):
            total += 1
            n = len(chunk.text or "")
            lengths.append(n)
            if n > strategy.max_chars:
                overlong += 1
    return {
        "chunks": total,
        "avg_chars": round(sum(lengths) / total, 1) if total else 0,
        "overlong_chunks": overlong,
        "max_chars": strategy.max_chars,
    }

