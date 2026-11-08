"""A9: the embedding profile contract, tested on its own.

Plan 03 (T05) promised 'tests/test_embedding_profile.py' and named it in
the acceptance command. The file never existed.

An embedding profile is a **claim**: "these results came from this
backend". The rule the module docstring states is the right one:

    the returned provider always carries a stamped profile_id, so results
    are never claimed without naming the backend.

And the second rule matters just as much:

    hash-v1 is NOT production embedding quality. Never claim hash-v1
    results as production RAG without recording the profile id.

So the tests here check that the claim is always made, that the local
fallback never *claims* to be production quality, and that a profile
label actually determines the backend.
"""

from __future__ import annotations

import pytest

from aiyykf.knowledge.embeddings import (
    HashEmbeddingProvider,
    OpenAICompatibleEmbeddingProvider,
    get_embedding_provider,
)


# ---------------------------------------------------------------------------
# every provider names itself
# ---------------------------------------------------------------------------


def test_the_hash_provider_carries_its_profile_id() -> None:
    provider = HashEmbeddingProvider()
    assert provider.profile_id == "hash-v1"


def test_the_openai_provider_carries_its_profile_id() -> None:
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:1", api_key="k", model="bge-m3"
    )
    assert provider.profile_id == "openai-compatible/bge-m3"


def test_the_hash_provider_declares_it_is_not_production_quality() -> None:
    """本地兜底**必须**承认自己不是生产质量 —— 否则结果会被当成真的。

    这是整套系统里最容易造成误判的一处：hash-v1 是一个词面重叠的
    替身，不是向量模型。
    """
    assert HashEmbeddingProvider().production_quality is False


def test_the_openai_provider_declares_production_quality() -> None:
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:1", api_key="k", model="bge-m3"
    )
    assert provider.production_quality is True


# ---------------------------------------------------------------------------
# the profile label selects the backend
# ---------------------------------------------------------------------------


def test_the_hash_profile_selects_the_local_provider() -> None:
    assert isinstance(get_embedding_provider("hash-v1"), HashEmbeddingProvider)
    assert isinstance(get_embedding_provider("hash"), HashEmbeddingProvider)


def test_an_openai_profile_selects_the_remote_provider(monkeypatch) -> None:
    """openai-compatible/<model> 走远端后端 —— base_url 必须先配好。

    配��� base_url 就报错是对的：与其默默退回本地兜底，
    不如明说「你要的��后端没配」。
    """
    monkeypatch.setenv("AIYYKF_EMBEDDING_BASE_URL", "http://127.0.0.1:11434/v1")
    provider = get_embedding_provider("openai-compatible/some-model")
    assert isinstance(provider, OpenAICompatibleEmbeddingProvider)
    assert provider.profile_id == "openai-compatible/some-model"


def test_an_openai_profile_without_a_base_url_is_refused(monkeypatch) -> None:
    """没配 base_url 就报错 —— 不能默默退回本地兜底。"""
    monkeypatch.delenv("AIYYKF_EMBEDDING_BASE_URL", raising=False)
    with pytest.raises(ValueError):
        get_embedding_provider("openai-compatible/some-model")


def test_an_unknown_profile_is_refused() -> None:
    """不知道的 profile 必须报错 —— 不能悄悄退回本地兜底。

    悄悄退回 = 结果看起来正常，但已经不是你要的那个后端了。
    """
    with pytest.raises(ValueError):
        get_embedding_provider("no-such-profile")


def test_an_openai_profile_without_a_model_is_refused() -> None:
    with pytest.raises(ValueError):
        get_embedding_provider("openai-compatible/")


def test_the_profile_label_is_normalized_to_lower_case() -> None:
    assert isinstance(get_embedding_provider("HASH-V1"), HashEmbeddingProvider)


# ---------------------------------------------------------------------------
# the embedding itself
# ---------------------------------------------------------------------------


def test_the_hash_provider_returns_one_vector_per_text() -> None:
    provider = HashEmbeddingProvider()
    vectors = provider.embed(["一", "二", "三"])
    assert len(vectors) == 3
    assert all(len(v) == provider.dim for v in vectors)


def test_the_hash_provider_is_deterministic() -> None:
    """同样的文本必须给出同样的向量 —— 否则缓存和回归都失效。"""
    a = HashEmbeddingProvider().embed(["病假需要什么材料"])
    b = HashEmbeddingProvider().embed(["病假需要什么材料"])
    assert a == b


def test_the_hash_provider_normalizes_the_vectors() -> None:
    """单位向量 —— 不然相似度的量纲就不对。"""
    import math

    for vec in HashEmbeddingProvider().embed(["病假", "年假", ""]):
        norm = math.sqrt(sum(x * x for x in vec))
        assert norm == pytest.approx(1.0, abs=1e-9) or norm == 0.0


def test_the_hash_provider_gives_different_texts_different_vectors() -> None:
    a = HashEmbeddingProvider().embed(["病假"])[0]
    b = HashEmbeddingProvider().embed(["年假"])[0]
    assert a != b


def test_the_hash_provider_handles_an_empty_text() -> None:
    """空文本不能崩 —— 切片边界上会出现空串。"""
    vec = HashEmbeddingProvider().embed([""])[0]
    assert len(vec) == HashEmbeddingProvider().dim


def test_the_hash_provider_rejects_a_non_positive_dimension() -> None:
    with pytest.raises(ValueError):
        HashEmbeddingProvider(dim=0)


# ---------------------------------------------------------------------------
# the env override
# ---------------------------------------------------------------------------


def test_the_env_can_force_the_hash_provider(monkeypatch) -> None:
    monkeypatch.setenv("AIYYKF_EMBEDDING_PROVIDER", "hash")
    assert isinstance(get_embedding_provider(), HashEmbeddingProvider)


def test_the_env_base_url_selects_the_remote_provider(monkeypatch) -> None:
    monkeypatch.delenv("AIYYKF_EMBEDDING_PROVIDER", raising=False)
    monkeypatch.setenv("AIYYKF_EMBEDDING_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("AIYYKF_EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("AIYYKF_EMBEDDING_API_KEY", "k")
    provider = get_embedding_provider()
    assert isinstance(provider, OpenAICompatibleEmbeddingProvider)
    assert provider.profile_id == "openai-compatible/bge-m3"


def test_the_settings_object_can_force_the_hash_provider() -> None:
    """管理员强制降级时，必须真的降级 —— 而且仍然如实标 profile。"""
    from aiyykf.core.runtime_config import EmbeddingSettings

    provider = get_embedding_provider(
        settings=EmbeddingSettings(provider="hash", base_url="http://x", model="m")
    )
    assert isinstance(provider, HashEmbeddingProvider)
    assert provider.profile_id == "hash-v1"


def test_the_settings_report_their_effective_profile_without_building_a_client() -> None:
    """effective_profile 只做标签，不发请求 —— 管理员界面要用它。"""
    from aiyykf.core.runtime_config import EmbeddingSettings

    forced = EmbeddingSettings(provider="hash", base_url="http://x", model="m")
    assert forced.effective_profile == "hash-v1"
    assert forced.production_quality is False

    remote = EmbeddingSettings(provider="", base_url="http://x", model="bge-m3")
    assert remote.effective_profile == "openai-compatible/bge-m3"
    assert remote.production_quality is True


def test_settings_without_a_base_url_fall_back_to_hash() -> None:
    """只配了 model 没配 base_url —— 用不了远端，如实退回本地。"""
    from aiyykf.core.runtime_config import EmbeddingSettings

    settings = EmbeddingSettings(provider="", base_url="", model="bge-m3")
    assert settings.effective_profile == "hash-v1"
    assert isinstance(get_embedding_provider(settings=settings), HashEmbeddingProvider)
