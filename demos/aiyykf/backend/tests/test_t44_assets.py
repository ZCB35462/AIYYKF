"""T44: asset resolution must not depend on the directory depth (T44).

Before T44 every asset path was written as ``parents[4]``, which silently
breaks as soon as the package is not at its development location. In the
container the package sits at ``/app/src/aiyykf`` so ``parents[4]`` was
``/`` and every question failed with a 500.

These tests pin the resolution order and the failure mode.
"""

from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from aiyykf.core import assets  # noqa: E402


def test_catalog_resolves_to_a_real_file() -> None:
    path = assets.catalog_path()
    assert path.is_file(), path
    assert path.name == "metrics-v1.yaml"


def test_corpus_resolves_to_a_real_directory() -> None:
    path = assets.corpus_dir()
    assert path.is_dir(), path


def test_the_filesystem_root_is_never_an_asset_root() -> None:
    """A stray /assets on the host must not win over the real one."""
    for candidate in assets._project_roots():
        assert candidate != candidate.parent, candidate


def test_an_explicit_override_wins(monkeypatch, tmp_path) -> None:
    """AIYYKF_ASSETS_DIR points at the assets directory itself."""
    root = tmp_path / "elsewhere"
    (root / "catalogs").mkdir(parents=True)
    (root / "catalogs" / "metrics-v1.yaml").write_text("m: {}", encoding="utf-8")
    monkeypatch.setenv("AIYYKF_ASSETS_DIR", str(root))
    assert assets.catalog_path() == root / "catalogs" / "metrics-v1.yaml"


def test_the_container_layout_resolves_under_aiyykf_root(
    monkeypatch, tmp_path
) -> None:
    """The container layout puts assets under AIYYKF_ROOT/assets."""
    root = tmp_path / "app"
    (root / "assets" / "catalogs").mkdir(parents=True)
    (root / "assets" / "catalogs" / "metrics-v1.yaml").write_text("m: {}", encoding="utf-8")
    monkeypatch.delenv("AIYYKF_ASSETS_DIR", raising=False)
    monkeypatch.setenv("AIYYKF_ROOT", str(root))
    # Pretend the package is not in a development checkout, so the only
    # candidate left is the container root.
    monkeypatch.setattr(assets, "_project_roots", lambda: [root])
    resolved = assets.resolve_asset_dir("catalogs", "metrics-v1.yaml")
    assert resolved == root / "assets" / "catalogs" / "metrics-v1.yaml"


def test_the_container_layout_resolves_the_eval_banks(
    monkeypatch, tmp_path
) -> None:
    root = tmp_path / "app"
    (root / "eval").mkdir(parents=True)
    (root / "eval" / "dev_cases.json").write_text("{}", encoding="utf-8")
    monkeypatch.delenv("AIYYKF_EVAL_DIR", raising=False)
    monkeypatch.setenv("AIYYKF_ROOT", str(root))
    monkeypatch.setattr(assets, "_project_roots", lambda: [root])
    assert assets.eval_root() == root / "eval"


def test_the_root_env_var_is_a_candidate_root(monkeypatch, tmp_path) -> None:
    """AIYYKF_ROOT must be searched even when the checkout also exists."""
    monkeypatch.setenv("AIYYKF_ROOT", str(tmp_path))
    assert tmp_path in assets._project_roots()


def test_a_missing_asset_still_reports_the_expected_path(monkeypatch, tmp_path) -> None:
    """When nothing exists the caller gets a predictable path, not a random one."""
    monkeypatch.delenv("AIYYKF_ASSETS_DIR", raising=False)
    monkeypatch.setenv("AIYYKF_ROOT", str(tmp_path))
    resolved = assets.resolve_asset_dir("catalogs", "nope.yaml")
    assert resolved.name == "nope.yaml"
    assert resolved.parent.name == "catalogs"


def test_every_asset_call_site_uses_the_shared_resolver() -> None:
    """No module may hard-code parents[N] to find an asset any more."""
    pkg = Path(assets.__file__).resolve().parent.parent
    offenders: list[str] = []
    for path in pkg.rglob("*.py"):
        if path.name == "assets.py":
            continue
        text = path.read_text(encoding="utf-8")
        if "parents[4]" in text:
            offenders.append(str(path.relative_to(pkg)))
    assert not offenders, offenders
