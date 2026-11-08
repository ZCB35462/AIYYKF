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
