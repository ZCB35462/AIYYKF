"""Resolve the packaged asset directories (catalog / corpus / eval suites).

Why this module exists
-------------------
The asset paths used to be written as ``Path(__file__).resolve().parents[4]``
in every call site. That works only for one specific directory depth:

    demos/aiyykf/backend/src/aiyykf/<pkg>/<file>.py   -> parents[4] = demos/aiyykf

As soon as the package is installed or copied somewhere else the depth
changes and ``parents[4]`` points at the filesystem root. T44 hit exactly
that: in the container the package lives at ``/app/src/aiyykf/...``, so
``parents[4]`` was ``/`` and the metric catalog was looked up at
``/assets/catalogs/metrics-v1.yaml`` -> 500 on every question.

How the assets are found
-----------------------
Everything the application ships as read-only data lives under an *assets
directory* that holds ``catalogs/`` and ``reviewed-corpus/``. The evaluation
banks live next to it, under ``eval/``. Three places are searched, in order:

1. ``AIYYKF_ASSETS_DIR`` - the assets directory itself (explicit override),
2. ``<package>/../../../../assets`` - the development checkout,
3. ``$AIYYKF_ROOT/assets`` - the container / deployment layout.

Only the first candidate that actually contains the wanted path wins, so a
wrong guess degrades to "not found here" instead of a confusing error. A
filesystem root is never accepted as a candidate.
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "asset_root",
    "catalog_path",
    "corpus_dir",
    "eval_root",
    "resolve_asset_dir",
]


def _project_roots() -> list[Path]:
    """Directories that may hold ``assets/`` and ``eval/`` side by side."""
    roots: list[Path] = []

    # development checkout: demos/aiyykf/backend/src/aiyykf/core/assets.py
    #   parents[4] -> demos/aiyykf
    try:
        roots.append(Path(__file__).resolve().parents[4])
    except IndexError:  # pragma: no cover - only if the tree is too shallow
        pass

    # container / deployment layout: AIYYKF_ROOT=/app, assets live in /app/assets
    root = os.environ.get("AIYYKF_ROOT", "").strip()
    if root:
        roots.append(Path(root))

    # A filesystem root is never a sensible project root: it happens exactly
    # when the package sits directly under /, and then a stray /assets
    # directory on the host would win over the real one.
    return [r for r in roots if r != r.parent]


def _asset_dirs() -> list[Path]:
    """Candidate directories that hold ``catalogs/`` and ``reviewed-corpus/``."""
    dirs: list[Path] = []

    override = os.environ.get("AIYYKF_ASSETS_DIR", "").strip()
    if override:
        dirs.append(Path(override))

    dirs.extend(root / "assets" for root in _project_roots())

    return dirs


def _eval_dirs() -> list[Path]:
    """Candidate directories that hold the evaluation banks."""
    dirs: list[Path] = []

    override = os.environ.get("AIYYKF_EVAL_DIR", "").strip()
    if override:
        dirs.append(Path(override))

    dirs.extend(root / "eval" for root in _project_roots())

    return dirs


def _first_existing(candidates: list[Path], parts: tuple[str, ...]) -> Path:
    """The first candidate that contains ``parts``; otherwise the first one."""
    if not candidates:
        return Path(*parts) if parts else Path(".")
    for base in candidates:
        target = base.joinpath(*parts) if parts else base
        if target.exists():
            return target
    base = candidates[0]
    return base.joinpath(*parts) if parts else base


def resolve_asset_dir(*parts: str) -> Path:
    """Resolve a path inside the assets directory.

    ``parts`` is relative to the assets directory, e.g.
    ``resolve_asset_dir("catalogs", "metrics-v1.yaml")``.

    When nothing matches, the most likely location is returned anyway so the
    caller gets a clear "file not found" at the expected path instead of an
    arbitrary one.
    """
    return _first_existing(_asset_dirs(), parts)


def asset_root() -> Path:
    """The directory that holds ``catalogs/`` and ``reviewed-corpus/``."""
    dirs = _asset_dirs()
    if not dirs:
        return Path("assets")
    for base in dirs:
        if base.is_dir():
            return base
    return dirs[0]


def catalog_path(name: str = "metrics-v1.yaml") -> Path:
    """Path to the metric catalog YAML."""
    return resolve_asset_dir("catalogs", name)


def corpus_dir() -> Path:
    """Path to the active corpus directory.

    P3-A：只做委派 —— 语料包二选一（AIYYKF_CORPUS_PACK）由
    knowledge.corpus.resolve_corpus_dir() 裁定；路径解析逻辑（resolve_asset_dir）
    仍全部在本模块，此处不复制。
    """
    from ..knowledge.corpus import resolve_corpus_dir

    return resolve_corpus_dir()


def report_dir(*parts: str) -> Path:
    """Resolve a path inside the repo reports/ tree.

    T44 的约束是「路径解析只在本模块」—— P0/P1/P2 的报告产物在
    demos/aiyykf/reports/ 下（不在 assets/ 内），因此这里用 project roots
    解析，避免调用方再写 parents[4]。
    """
    return _first_existing([r / "reports" for r in _project_roots()], parts)


def eval_root() -> Path:
    """Path to the packaged evaluation banks."""
    return _first_existing(_eval_dirs(), ())
