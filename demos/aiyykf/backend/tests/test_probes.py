"""T01 dependency probes: real Qdrant HTTP check (not a stub)."""

from __future__ import annotations

from pathlib import Path

from aiyykf.core.probes import probe_qdrant, probe_model_config
from aiyykf.core.settings import Settings


def test_qdrant_probe_reports_unreachable_when_down() -> None:
    result = probe_qdrant(host="127.0.0.1", port=59999, timeout=0.3)
    assert result.ok is False
    assert "unreachable" in result.detail or "error" in result.detail.lower()


def test_qdrant_probe_ok_when_server_up() -> None:
    """Integration: requires local Qdrant (docker-compose infra)."""
    result = probe_qdrant(host="127.0.0.1", port=6333, timeout=2.0)
    if not result.ok:
        # Environment without Qdrant — do not fake a pass
        import pytest

        pytest.skip(f"Qdrant not available: {result.detail}")
    assert result.ok is True
    assert result.data is not None
    assert "collections" in result.data


def test_model_config_probe_requires_key_and_name() -> None:
    miss = probe_model_config(None, None)
    assert miss.ok is False
    assert "api_key" in miss.detail
    ok = probe_model_config("sk-demo", "gpt-4o-mini")
    assert ok.ok is True


def test_settings_production_probe_includes_qdrant(tmp_path: Path) -> None:
    settings = Settings(root=tmp_path, qdrant_port=59999)
    # force production probe path
    object.__setattr__(settings, "_dependency_checker", None)
    status = settings.dependency_status()
    assert "business_db" in status
    assert "qdrant" in status
    assert "model_config" in status
    # qdrant on dead port must be False via real HTTP probe
    assert status["qdrant"] is False
