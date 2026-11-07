"""RuntimeConfigStore + resolver: DB > env > default, persistence, masking."""

from __future__ import annotations

import pytest

from aiyykf.core.runtime_config import (
    EmbeddingSettings,
    ModelSettings,
    RuntimeConfigStore,
    mask_secret,
    resolve_embedding_settings,
    resolve_model_settings,
)

ENV_KEYS = (
    "AIYYKF_MODEL_API_KEY",
    "AIYYKF_MODEL_BASE_URL",
    "AIYYKF_MODEL_NAME",
    "AIYYKF_EMBEDDING_PROVIDER",
    "AIYYKF_EMBEDDING_BASE_URL",
    "AIYYKF_EMBEDDING_API_KEY",
    "AIYYKF_EMBEDDING_MODEL",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def store(tmp_path):
    s = RuntimeConfigStore(db_path=tmp_path / "var" / "app_state.sqlite")
    yield s
    s.close()


# --- store CRUD -------------------------------------------------------------


def test_set_get_clear_roundtrip(store):
    assert store.get("model.name") is None
    store.set("model.name", "deepseek-flash", updated_by="permission_admin")
    assert store.get("model.name") == "deepseek-flash"
    assert store.clear("model.name") is True
    assert store.get("model.name") is None
    assert store.clear("model.name") is False  # second clear: nothing to remove


def test_empty_value_rejected(store):
    with pytest.raises(ValueError):
        store.set("model.api_key", "")


def test_persistence_across_instances(tmp_path):
    db = tmp_path / "var" / "app_state.sqlite"
    first = RuntimeConfigStore(db_path=db)
    first.set("model.base_url", "https://api.example.com/v1", updated_by="u")
    first.close()
    second = RuntimeConfigStore(db_path=db)
    assert second.get("model.base_url") == "https://api.example.com/v1"
    assert second.snapshot() == {"model.base_url": "https://api.example.com/v1"}
    second.close()


def test_store_none_degrades_to_env(monkeypatch):
    monkeypatch.setenv("AIYYKF_MODEL_NAME", "env-model")
    resolved = resolve_model_settings(None)
    assert resolved.model == "env-model"
    assert resolved.sources["model.name"] == "env"


# --- model resolution -------------------------------------------------------


def test_model_precedence_db_over_env(store, monkeypatch):
    monkeypatch.setenv("AIYYKF_MODEL_NAME", "env-model")
    monkeypatch.setenv("AIYYKF_MODEL_API_KEY", "env-key-123456789")
    store.set("model.name", "db-model", updated_by="u")

    resolved = resolve_model_settings(store)
    assert resolved.model == "db-model"
    assert resolved.sources["model.name"] == "db"
    assert resolved.api_key == "env-key-123456789"
    assert resolved.sources["model.api_key"] == "env"
    assert resolved.mode == "real"


def test_model_clear_falls_back_to_env(store, monkeypatch):
    monkeypatch.setenv("AIYYKF_MODEL_NAME", "env-model")
    store.set("model.name", "db-model", updated_by="u")
    store.clear("model.name")
    resolved = resolve_model_settings(store)
    assert resolved.model == "env-model"
    assert resolved.sources["model.name"] == "env"


def test_model_default_when_nothing_configured(store):
    resolved = resolve_model_settings(store)
    assert resolved.api_key == "" and resolved.base_url == "" and resolved.model == ""
    assert resolved.mode == "stub"
    assert set(resolved.sources.values()) == {"default"}
    kwargs = resolved.as_gateway_kwargs()
    assert kwargs == {"api_key": None, "base_url": None, "model": None}


# --- embedding resolution ---------------------------------------------------


def test_embedding_effective_profile_openai_compatible(store):
    store.set("embedding.base_url", "https://relay.example.com/v1", updated_by="u")
    store.set("embedding.model", "text-embedding-3-small", updated_by="u")
    store.set("embedding.api_key", "rk-1234567890abcdef", updated_by="u")

    resolved = resolve_embedding_settings(store)
    assert resolved.effective_profile == "openai-compatible/text-embedding-3-small"
    assert resolved.production_quality is True
    assert resolved.forced_hash is False


def test_embedding_hash_when_incomplete(store):
    store.set("embedding.base_url", "https://relay.example.com/v1", updated_by="u")
    resolved = resolve_embedding_settings(store)
    assert resolved.effective_profile == "hash-v1"
    assert resolved.production_quality is False


def test_embedding_forced_hash(store):
    store.set("embedding.provider", "hash", updated_by="u")
    store.set("embedding.base_url", "https://relay.example.com/v1", updated_by="u")
    store.set("embedding.model", "text-embedding-3-small", updated_by="u")
    resolved = resolve_embedding_settings(store)
    assert resolved.forced_hash is True
    assert resolved.effective_profile == "hash-v1"


def test_embedding_env_fallback(store, monkeypatch):
    monkeypatch.setenv("AIYYKF_EMBEDDING_BASE_URL", "https://env.example.com/v1")
    monkeypatch.setenv("AIYYKF_EMBEDDING_MODEL", "env-embed")
    resolved = resolve_embedding_settings(store)
    assert resolved.base_url == "https://env.example.com/v1"
    assert resolved.effective_profile == "openai-compatible/env-embed"
    assert resolved.sources["embedding.model"] == "env"


# --- masking ------------------------------------------------------------------


def test_mask_secret_shapes():
    assert mask_secret("") == ""
    assert mask_secret("short") == "***"
    masked = mask_secret("sk-abcdefghijklmnop")
    assert masked.startswith("sk-") and masked.endswith("mnop") and "***" in masked
    assert "abcdefghijkl" not in masked


def test_settings_dataclasses_are_plain_values():
    m = ModelSettings(api_key="k", base_url="b", model="m")
    assert m.as_gateway_kwargs() == {"api_key": "k", "base_url": "b", "model": "m"}
    e = EmbeddingSettings(provider="", base_url="", api_key="", model="")
    assert e.effective_profile == "hash-v1"
