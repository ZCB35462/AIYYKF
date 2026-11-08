"""Embedding providers for T10-real dense retrieval.

Profiles
--------
- ``hash-v1``: deterministic local feature-hash embedding (stdlib only).
  NOT production embedding quality — it is a lexical overlap stand-in so the
  E0–E3 pipeline can run offline and reproducibly. Never claim hash-v1
  results as production RAG without recording the profile id.
- ``openai-compatible/<model>``: real HTTP embeddings via any
  OpenAI-compatible ``/embeddings`` endpoint.

DeepSeek does NOT offer an embeddings API — do not point AIYYKF_EMBEDDING_*
at api.deepseek.com. Use OpenAI / a dedicated embedding vendor / local
model, or stay on hash-v1.

Real API embeddings plug in via env (no code change):

    AIYYKF_EMBEDDING_BASE_URL   e.g. https://api.openai.com/v1
    AIYYKF_EMBEDDING_API_KEY
    AIYYKF_EMBEDDING_MODEL      e.g. text-embedding-3-small
    AIYYKF_EMBEDDING_PROVIDER   optional; "hash" forces the local fallback

Admin-configured overrides (runtime_config store, DB > env) reach this factory
via the ``settings`` argument (``core.runtime_config.EmbeddingSettings``);
when omitted the env-based selection below stays authoritative.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import urllib.request
from typing import TYPE_CHECKING, Any, Protocol, Sequence

from .retrieval import _tokenize

if TYPE_CHECKING:  # runtime_config has no dependency on this module
    from ..core.runtime_config import EmbeddingSettings

HASH_V1_PROFILE = "hash-v1"
HASH_V1_NOTE = (
    "hash-v1 is a deterministic lexical feature-hash stand-in, "
    "NOT production embedding quality"
)


class EmbeddingProvider(Protocol):
    """Embed texts into fixed-width float vectors.

    ``profile_id`` must identify the real backend (e.g. ``hash-v1``,
    ``openai-compatible/text-embedding-3-small``) so retrieval results can be
    labeled honestly. ``production_quality`` is False for placeholder profiles.
    """

    profile_id: str
    production_quality: bool

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class HashEmbeddingProvider:
    """Feature-hash bag-of-tokens embedding, L2-normalized. Profile: hash-v1."""

    profile_id = HASH_V1_PROFILE
    production_quality = False

    def __init__(self, dim: int = 128) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = dim

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in _tokenize(text):
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(x * x for x in vec))
        if norm == 0.0:
            return vec
        return [x / norm for x in vec]


class OpenAICompatibleEmbeddingProvider:
    """POST {base_url}/embeddings against an OpenAI-compatible API."""

    production_quality = True

    def __init__(self, *, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        # A8: the external-request cap. Every outbound call reserves one
        # slot first, so a runaway loop cannot become an unbounded bill.
        self.request_budget: Any = None

    @property
    def profile_id(self) -> str:
        return f"openai-compatible/{self.model}"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self.request_budget is not None:
            self.request_budget.require()
        body = json.dumps({"model": self.model, "input": list(texts)}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/embeddings",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        data = payload.get("data") or []
        ordered = sorted(data, key=lambda item: item.get("index", 0))
        return [list(map(float, item["embedding"])) for item in ordered]


def get_embedding_provider(
    profile_id: str | None = None,
    settings: "EmbeddingSettings | None" = None,
) -> EmbeddingProvider:
    """Factory for the embedding backend.

    Selection order:
    1. Explicit ``profile_id`` request (``hash-v1`` / ``hash`` /
       ``openai-compatible/<model>``).
    2. ``settings`` (core.runtime_config.EmbeddingSettings, admin overrides
       already merged over env): provider forced hash → local fallback;
       base_url + model → OpenAICompatibleEmbeddingProvider.
    3. ``AIYYKF_EMBEDDING_PROVIDER=hash`` forces the local fallback.
    4. ``AIYYKF_EMBEDDING_BASE_URL`` + ``AIYYKF_EMBEDDING_MODEL`` →
       OpenAICompatibleEmbeddingProvider (credentials from
       ``AIYYKF_EMBEDDING_API_KEY``).
    5. Otherwise hash-v1 with ``production_quality=False``.

    The returned provider always carries a stamped ``profile_id`` so results
    are never claimed without naming the backend.
    """
    if profile_id is not None:
        forced = profile_id.strip().lower()
        if forced in {"hash", HASH_V1_PROFILE}:
            return HashEmbeddingProvider()
        if forced.startswith("openai-compatible/"):
            model = profile_id.split("/", 1)[1].strip()
            if not model:
                raise ValueError("openai-compatible profile needs a model name")
            return _openai_provider(model)
        raise ValueError(f"unknown embedding profile: {profile_id}")

    if settings is not None:
        if settings.forced_hash or not (settings.base_url and settings.model):
            return HashEmbeddingProvider()
        return OpenAICompatibleEmbeddingProvider(
            base_url=settings.base_url,
            api_key=settings.api_key,
            model=settings.model,
        )

    env_forced = os.environ.get("AIYYKF_EMBEDDING_PROVIDER", "").strip().lower()
    if env_forced in {"hash", HASH_V1_PROFILE}:
        return HashEmbeddingProvider()
    base = os.environ.get("AIYYKF_EMBEDDING_BASE_URL", "").strip()
    model = os.environ.get("AIYYKF_EMBEDDING_MODEL", "").strip()
    if base and model:
        return _openai_provider(model)
    return HashEmbeddingProvider()


def _openai_provider(model: str) -> OpenAICompatibleEmbeddingProvider:
    base = os.environ.get("AIYYKF_EMBEDDING_BASE_URL", "").strip()
    if not base:
        raise ValueError("AIYYKF_EMBEDDING_BASE_URL is required for openai-compatible")
    return OpenAICompatibleEmbeddingProvider(
        base_url=base,
        api_key=os.environ.get("AIYYKF_EMBEDDING_API_KEY", "").strip(),
        model=model,
    )


def default_embedding_provider() -> EmbeddingProvider:
    """Pick the embedding backend from AIYYKF_EMBEDDING_* env, else hash-v1."""
    return get_embedding_provider()


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Pure-Python cosine similarity (numpy-free). Zero vector → 0.0."""
    if len(a) != len(b):
        raise ValueError("vector length mismatch")
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))
