"""Factory tests: get_embedding_provider selection + honest profile_id stamping."""

from __future__ import annotations

from pathlib import Path

import pytest

from aiyykf.knowledge.embeddings import (
    HASH_V1_PROFILE,
    HashEmbeddingProvider,
    OpenAICompatibleEmbeddingProvider,
    get_embedding_provider,
)
from aiyykf.knowledge.pipeline import PROFILE_E1, hybrid_retrieve
from aiyykf.knowledge.splitters import Chunk

_EMBED_ENV_KEYS = (
    "AIYYKF_EMBEDDING_PROVIDER",
    "AIYYKF_EMBEDDING_BASE_URL",
    "AIYYKF_EMBEDDING_API_KEY",
    "AIYYKF_EMBEDDING_MODEL",
)


def _clear_embed_env(monkeypatch) -> None:
    for key in _EMBED_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _set_openai_env(monkeypatch) -> None:
    monkeypatch.setenv("AIYYKF_EMBEDDING_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("AIYYKF_EMBEDDING_API_KEY", "test-key")
    monkeypatch.setenv("AIYYKF_EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.delenv("AIYYKF_EMBEDDING_PROVIDER", raising=False)


def test_factory_selects_openai_compatible_from_env(monkeypatch) -> None:
    _set_openai_env(monkeypatch)
    p = get_embedding_provider()
    assert isinstance(p, OpenAICompatibleEmbeddingProvider)
    assert p.production_quality is True
    assert p.model == "text-embedding-3-small"
    assert p.base_url == "http://127.0.0.1:9/v1"


def test_factory_missing_env_stays_hash_v1(monkeypatch) -> None:
    _clear_embed_env(monkeypatch)
    p = get_embedding_provider()
    assert isinstance(p, HashEmbeddingProvider)
    assert p.profile_id == HASH_V1_PROFILE
    assert p.production_quality is False


def test_factory_forced_hash_overrides_env(monkeypatch) -> None:
    _set_openai_env(monkeypatch)
    monkeypatch.setenv("AIYYKF_EMBEDDING_PROVIDER", "hash")
    p = get_embedding_provider()
    assert isinstance(p, HashEmbeddingProvider)
    assert p.profile_id == HASH_V1_PROFILE


def test_factory_profile_id_stamped_on_provider(monkeypatch) -> None:
    _clear_embed_env(monkeypatch)
    p = get_embedding_provider()
    assert p.profile_id == HASH_V1_PROFILE

    _set_openai_env(monkeypatch)
    p2 = get_embedding_provider()
    assert p2.profile_id == "openai-compatible/text-embedding-3-small"

    forced = get_embedding_provider(HASH_V1_PROFILE)
    assert isinstance(forced, HashEmbeddingProvider)
    assert forced.profile_id == HASH_V1_PROFILE


def test_factory_result_profile_id_stamped_on_hits(monkeypatch) -> None:
    _clear_embed_env(monkeypatch)
    provider = get_embedding_provider()
    chunks = [
        Chunk(chunk_id="A", doc_id="dA", text="请假申请 请假申请 请假申请", start=0, end=12, ordinal=0),
        Chunk(chunk_id="B", doc_id="dB", text="报销发票行程单", start=0, end=7, ordinal=0),
    ]
    hits = hybrid_retrieve("请假申请", chunks, PROFILE_E1, k=2, embedding_provider=provider)
    assert hits
    for h in hits:
        assert h.embedding_profile == provider.profile_id
        assert h.profile_id == f"E1-dense/{provider.profile_id}"
        assert provider.profile_id in h.profile_id


def test_factory_unknown_profile_id_rejected(monkeypatch) -> None:
    _clear_embed_env(monkeypatch)
    with pytest.raises(ValueError):
        get_embedding_provider("not-a-profile")


def test_factory_openai_profile_id_uses_env_credentials(monkeypatch) -> None:
    _set_openai_env(monkeypatch)
    p = get_embedding_provider("openai-compatible/text-embedding-3-large")
    assert isinstance(p, OpenAICompatibleEmbeddingProvider)
    assert p.model == "text-embedding-3-large"
    assert p.api_key == "test-key"
    assert p.profile_id == "openai-compatible/text-embedding-3-large"
