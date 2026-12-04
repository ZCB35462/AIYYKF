"""Runtime model/embedding config: admin overrides over env (T-settings).

Precedence per field: admin DB override (app_state.sqlite ``runtime_config``)
> environment variable > empty default. Consumers construct clients per
request, so a saved override takes effect on the next call without restart.

Secret values (``*.api_key``) never leave this module except when building
clients; API views expose ``api_key_set`` + a short mask only.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from typing import Any
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runtime_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    is_secret INTEGER NOT NULL DEFAULT 0,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""

MODEL_API_KEY = "model.api_key"
MODEL_BASE_URL = "model.base_url"
MODEL_NAME = "model.name"
EMBEDDING_PROVIDER = "embedding.provider"
EMBEDDING_BASE_URL = "embedding.base_url"
EMBEDDING_API_KEY = "embedding.api_key"
EMBEDDING_MODEL = "embedding.model"

MODEL_KEYS = (MODEL_API_KEY, MODEL_BASE_URL, MODEL_NAME)
EMBEDDING_KEYS = (
    EMBEDDING_PROVIDER,
    EMBEDDING_BASE_URL,
    EMBEDDING_API_KEY,
    EMBEDDING_MODEL,
)

_SECRET_KEYS = {MODEL_API_KEY, EMBEDDING_API_KEY}

# admin key -> env var (env stays the bootstrap fallback, never overwritten)
_ENV_MAP = {
    MODEL_API_KEY: "AIYYKF_MODEL_API_KEY",
    MODEL_BASE_URL: "AIYYKF_MODEL_BASE_URL",
    MODEL_NAME: "AIYYKF_MODEL_NAME",
    EMBEDDING_PROVIDER: "AIYYKF_EMBEDDING_PROVIDER",
    EMBEDDING_BASE_URL: "AIYYKF_EMBEDDING_BASE_URL",
    EMBEDDING_API_KEY: "AIYYKF_EMBEDDING_API_KEY",
    EMBEDDING_MODEL: "AIYYKF_EMBEDDING_MODEL",
}


class RuntimeConfigError(ValueError):
    """Invalid runtime config value (bad URL, inconsistent fields)."""


def mask_secret(value: str) -> str:
    """Short display mask; never reveal enough to reuse the key."""
    if not value:
        return ""
    if len(value) <= 8:
        return "***"
    return f"{value[:3]}***{value[-4:]}"


@dataclass(frozen=True)
class ModelSettings:
    """Resolved text-model connection settings."""

    api_key: str = ""
    base_url: str = ""
    model: str = ""
    sources: dict[str, str] = field(default_factory=dict)  # field -> db|env|default

    @property
    def mode(self) -> str:
        return "real" if self.api_key else "stub"

    def as_gateway_kwargs(self) -> dict[str, str | None]:
        """Feed ModelGateway without bypassing its own env/default fallback."""
        return {
            "api_key": self.api_key or None,
            "base_url": self.base_url or None,
            "model": self.model or None,
        }


@dataclass(frozen=True)
class EmbeddingSettings:
    """Resolved embedding connection settings (provider '' = auto)."""

    provider: str = ""
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    sources: dict[str, str] = field(default_factory=dict)

    @property
    def forced_hash(self) -> bool:
        return self.provider.strip().lower() in {"hash", "hash-v1"}

    @property
    def effective_profile(self) -> str:
        """Profile label without building the client (labels only, no calls)."""
        if self.forced_hash or not (self.base_url and self.model):
            return "hash-v1"
        return f"openai-compatible/{self.model}"

    @property
    def production_quality(self) -> bool:
        return self.effective_profile != "hash-v1"


class RuntimeConfigStore:
    """SQLite-backed admin overrides; additive table in app_state.sqlite.

    **线程安全**：同 AccountStore —— 一条连接 + FastAPI 线程池 = 并发崩。
    2026-11-08 实测：AccountStore 在并发下 532 次异常，本 store 结构完全相同，
    所以同样用 RLock 把连接访问串行化。
    """

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._db_path = Path(db_path) if db_path else None
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        if self._db_path is not None:
            self._open(self._db_path)

    @classmethod
    def from_root(cls, root: Path | str) -> "RuntimeConfigStore":
        return cls(Path(root) / "var" / "app_state.sqlite")

    def _open(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("RuntimeConfigStore has no db_path")
        return self._conn

    def get(self, key: str) -> str | None:
        with self._lock:
            row = self._require_conn().execute(
                "SELECT value FROM runtime_config WHERE key = ?", (key,)
            ).fetchone()
            return None if row is None else row["value"]

    def set(self, key: str, value: str, updated_by: str = "") -> None:
        if not value:
            raise RuntimeConfigError("empty value; use clear() to remove an override")
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO runtime_config (key, value, is_secret, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    is_secret = excluded.is_secret,
                    updated_by = excluded.updated_by,
                    updated_at = excluded.updated_at
                """,
                (
                    key,
                    value,
                    1 if key in _SECRET_KEYS else 0,
                    updated_by,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
            conn.commit()

    def clear(self, key: str) -> bool:
        """Remove one override (falls back to env). Returns True if it existed."""
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute("DELETE FROM runtime_config WHERE key = ?", (key,))
            conn.commit()
            return cur.rowcount > 0

    def snapshot(self) -> dict[str, str]:
        with self._lock:
            rows = self._require_conn().execute(
                "SELECT key, value FROM runtime_config"
            ).fetchall()
            return {r["key"]: r["value"] for r in rows}

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


def _resolve_field(key: str, db_value: str | None) -> tuple[str, str]:
    if db_value:  # stored "" never happens (set() rejects, clear() deletes)
        return db_value, "db"
    env_value = os.environ.get(_ENV_MAP.get(key, ""), "").strip()
    if env_value:
        return env_value, "env"
    return "", "default"


def _resolve_many(
    keys: tuple[str, ...], overrides: dict[str, str] | None
) -> tuple[list[str], dict[str, str]]:
    db = overrides if overrides is not None else {}
    values: list[str] = []
    sources: dict[str, str] = {}
    for key in keys:
        value, source = _resolve_field(key, db.get(key))
        values.append(value)
        sources[key] = source
    return values, sources


def resolve_model_settings(
    store: RuntimeConfigStore | None,
) -> ModelSettings:
    """DB > env > empty. ``store=None`` degrades to env-only (scripts/tests)."""
    overrides = store.snapshot() if store is not None else None
    (api_key, base_url, model), sources = _resolve_many(
        MODEL_KEYS, overrides
    )
    return ModelSettings(
        api_key=api_key, base_url=base_url, model=model, sources=sources
    )


def resolve_embedding_settings(
    store: RuntimeConfigStore | None,
) -> EmbeddingSettings:
    overrides = store.snapshot() if store is not None else None
    (provider, base_url, api_key, model), sources = _resolve_many(
        EMBEDDING_KEYS, overrides
    )
    return EmbeddingSettings(
        provider=provider, base_url=base_url, api_key=api_key, model=model,
        sources=sources,
    )




# ---------------------------------------------------------------------------
# P5-B：按用途的模型配置（chat / embedding / rerank / judge）
# 用途键（purpose.<用途>.<字段>）优先；未配置的用途回落现有单模型/嵌入字段
# （向后兼容，默认行为不变）。每用途独立 fingerprint，互不影响。
# ---------------------------------------------------------------------------

PURPOSES: tuple[str, ...] = ("chat", "embedding", "rerank", "judge")
_PURPOSE_FIELDS = ("api_key", "base_url", "model", "provider")


def purpose_key(purpose: str, field_name: str) -> str:
    return f"purpose.{purpose}.{field_name}"


@dataclass(frozen=True)
class PurposeModelSettings:
    """一个用途的有效配置：显式用途键优先，缺项回落通用配置。"""

    purpose: str
    api_key: str
    base_url: str
    model: str
    provider: str = ""
    configured: bool = False  # 是否存在该用途的显式配置
    source: str = "fallback"  # purpose | fallback

    @property
    def api_key_set(self) -> bool:
        return bool(self.api_key)


def resolve_purpose_settings(
    store: RuntimeConfigStore | None, purpose: str
) -> PurposeModelSettings:
    """按用途解析模型配置；未配置用途回落现有单模型/嵌入字段。"""
    if purpose not in PURPOSES:
        raise RuntimeConfigError(f"未知用途: {purpose!r}")
    overrides = store.snapshot() if store is not None else {}
    fallback_model = resolve_model_settings(store)
    fallback_emb = resolve_embedding_settings(store)

    values: dict[str, str] = {}
    configured = False
    for field_name in _PURPOSE_FIELDS:
        key = purpose_key(purpose, field_name)
        if key in overrides:
            configured = True
            values[field_name] = str(overrides.get(key) or "")
            continue
        if purpose == "embedding":
            values[field_name] = str(getattr(fallback_emb, field_name, "") or "")
        else:
            values[field_name] = str(getattr(fallback_model, field_name, "") or "")
    if (
        purpose_key(purpose, "base_url") in overrides
        and purpose_key(purpose, "api_key") not in overrides
    ):
        fallback_base = fallback_emb.base_url if purpose == "embedding" else fallback_model.base_url
        if not same_origin(values["base_url"], fallback_base):
            values["api_key"] = ""
    return PurposeModelSettings(
        purpose=purpose,
        api_key=values["api_key"],
        base_url=values["base_url"],
        model=values["model"],
        provider=values["provider"],
        configured=configured,
        source="purpose" if configured else "fallback",
    )


def purpose_fingerprint(store: RuntimeConfigStore | None, purpose: str) -> dict[str, Any]:
    """用途级视图/指纹：**不含 api_key 明文**（只有 api_key_set）。"""
    import hashlib

    settings = resolve_purpose_settings(store, purpose)
    digest = hashlib.sha256(
        f"{purpose}|{settings.provider}|{settings.base_url}|{settings.model}|{settings.api_key}".encode("utf-8")
    ).hexdigest()[:16]
    return {
        "purpose": purpose,
        "configured": settings.configured,
        "status": "CONFIGURED" if settings.configured else "NOT CONFIGURED",
        "source": settings.source,
        "provider": settings.provider,
        "base_url": settings.base_url,
        "model": settings.model,
        "api_key_set": settings.api_key_set,
        "fingerprint": digest,
    }


def url_origin(url: str) -> tuple[str, str, int] | None:
    """Return a normalized (scheme, host, port) without userinfo or path."""
    try:
        parsed = urlsplit((url or "").strip())
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        if scheme not in {"http", "https"} or not host:
            return None
        port = parsed.port or (443 if scheme == "https" else 80)
        return scheme, host, port
    except ValueError:
        return None


def same_origin(left: str, right: str) -> bool:
    left_origin = url_origin(left)
    return left_origin is not None and left_origin == url_origin(right)


def validate_model_overrides(overrides: dict[str, str]) -> None:
    """Save-time checks for the admin payload (absent fields not validated)."""
    if "base_url" in overrides and overrides["base_url"]:
        _check_url(overrides["base_url"])


def validate_embedding_overrides(overrides: dict[str, str]) -> None:
    if "base_url" in overrides and overrides["base_url"]:
        _check_url(overrides["base_url"])
    if "provider" in overrides and overrides["provider"] not in {"", "auto", "hash"}:
        raise RuntimeConfigError(
            'embedding.provider 仅支持 "auto" 或 "hash"（强制本地回退）'
        )


def _check_url(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise RuntimeConfigError(f"base_url 必须是有效的 http:// 或 https:// 地址: {url[:40]}")
    if parsed.username or parsed.password:
        raise RuntimeConfigError("base_url 不得包含用户名或密码")
    if parsed.fragment:
        raise RuntimeConfigError("base_url 不得包含 URL 片段")
