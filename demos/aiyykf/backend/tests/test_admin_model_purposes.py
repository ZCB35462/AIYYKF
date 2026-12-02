"""P5-B 后台模型配置按用途分组测试（chat/embedding/rerank/judge）。

回执约束：未配置用途回落通用配置（默认行为不变）；未知用途 4xx；
每用途独立 fingerprint（embedding 变更不影响 chat，反之亦然）；
任何响应不含 api_key 明文；embedding 变更提示需重建索引；
judge 未配置显示 NOT CONFIGURED；temperature=0 等线上默认保持。
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.runtime_config import (
    PURPOSES,
    RuntimeConfigStore,
    resolve_purpose_settings,
)
from aiyykf.core.settings import Settings
from aiyykf.main import create_app


def _store(tmp_path: Path) -> RuntimeConfigStore:
    return RuntimeConfigStore(db_path=tmp_path / "cfg.sqlite")


def _client(tmp_path: Path) -> tuple[TestClient, str]:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    client = TestClient(app)
    login = client.post(
        "/api/auth/login",
        json={"username": "permission_admin", "password": "demo-admin"},
    )
    assert login.status_code == 200, login.text
    return client, login.json()["csrf_token"]


def _headers(csrf: str) -> dict:
    return {"X-CSRF-Token": csrf}


def test_default_fallback_to_single_model_config(tmp_path: Path) -> None:
    """未配置用途回落现有单模型/嵌入字段（向后兼容，默认行为不变）。"""
    cfg = _store(tmp_path)
    cfg.set("model.name", "base-model", updated_by="t")
    cfg.set("model.api_key", "sk-base", updated_by="t")
    cfg.set("embedding.model", "emb-model", updated_by="t")

    chat = resolve_purpose_settings(cfg, "chat")
    assert chat.model == "base-model" and chat.api_key == "sk-base"
    assert chat.configured is False and chat.source == "fallback"

    emb = resolve_purpose_settings(cfg, "embedding")
    assert emb.model == "emb-model"  # embedding 用途回落 embedding.* 字段
    assert emb.configured is False

    judge = resolve_purpose_settings(cfg, "judge")  # judge 同样回落通用模型
    assert judge.model == "base-model" and judge.configured is False


def test_purpose_base_url_change_does_not_inherit_global_api_key(tmp_path: Path) -> None:
    cfg = _store(tmp_path)
    cfg.set("model.base_url", "https://global.example/v1", updated_by="t")
    cfg.set("model.api_key", "sk-global-secret", updated_by="t")
    cfg.set("purpose.judge.base_url", "https://judge.example/v1", updated_by="t")

    judge = resolve_purpose_settings(cfg, "judge")
    assert judge.base_url == "https://judge.example/v1"
    assert judge.api_key == ""


def test_unconfigured_judge_shows_not_configured(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.get("/api/admin/settings", headers=_headers(csrf))
    assert r.status_code == 200, r.text
    judge = r.json()["purposes"]["judge"]
    assert judge["status"] == "NOT CONFIGURED"
    assert judge["configured"] is False
    assert set(r.json()["purposes"]) == set(PURPOSES)


def test_per_purpose_save_and_read(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.put(
        "/api/admin/settings",
        headers=_headers(csrf),
        json={"purposes": {"judge": {"model": "judge-model", "base_url": "http://127.0.0.1:1/v1"}}},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] is True
    assert body["settings"]["purposes"]["judge"]["status"] == "CONFIGURED"
    assert body["settings"]["purposes"]["judge"]["model"] == "judge-model"
    # chat 未动：仍是回落
    assert body["settings"]["purposes"]["chat"]["configured"] is False
    assert body["settings"]["purposes"]["chat"]["source"] == "fallback"


def test_unknown_purpose_rejected(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.put(
        "/api/admin/settings",
        headers=_headers(csrf),
        json={"purposes": {"translator": {"model": "x"}}},
    )
    assert r.status_code in (400, 422)
    assert r.json()["error"]["code"] == "UNKNOWN_PURPOSE"


def test_model_test_endpoint_per_purpose(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.post(
        "/api/admin/settings/model/test",
        headers=_headers(csrf),
        json={"purpose": "rerank", "model": "rerank-model", "base_url": "http://127.0.0.1:1/v1", "api_key": "sk-t"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["purpose"] == "rerank"  # 分用途测试
    assert body["model"] == "rerank-model"
    assert isinstance(body["fingerprint"], str) and len(body["fingerprint"]) == 16
    # 缺省 purpose = chat
    r2 = client.post(
        "/api/admin/settings/model/test", headers=_headers(csrf), json={"model": "chat-model"}
    )
    assert r2.status_code == 200 and r2.json()["purpose"] == "chat"
    # 未知用途 4xx
    r3 = client.post(
        "/api/admin/settings/model/test",
        headers=_headers(csrf),
        json={"purpose": "translator"},
    )
    assert r3.status_code in (400, 422)
    assert r3.json()["error"]["code"] == "UNKNOWN_PURPOSE"


def test_fingerprints_are_independent_per_purpose(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    before = client.get("/api/admin/settings", headers=_headers(csrf)).json()["purposes"]
    # chat 变更 → chat 指纹变，embedding 指纹不变
    client.put(
        "/api/admin/settings",
        headers=_headers(csrf),
        json={"purposes": {"chat": {"model": "chat-v2"}}},
    )
    mid = client.get("/api/admin/settings", headers=_headers(csrf)).json()["purposes"]
    assert mid["chat"]["fingerprint"] != before["chat"]["fingerprint"]
    assert mid["embedding"]["fingerprint"] == before["embedding"]["fingerprint"]
    # embedding 反向不影响 chat
    client.put(
        "/api/admin/settings",
        headers=_headers(csrf),
        json={"purposes": {"embedding": {"model": "emb-v2", "base_url": "http://127.0.0.1:1/v1"}}},
    )
    after = client.get("/api/admin/settings", headers=_headers(csrf)).json()["purposes"]
    assert after["embedding"]["fingerprint"] != mid["embedding"]["fingerprint"]
    assert after["chat"]["fingerprint"] == mid["chat"]["fingerprint"]


def test_no_api_key_plaintext_in_responses(tmp_path: Path) -> None:
    secret = "sk-secret-xyz-789"
    client, csrf = _client(tmp_path)
    r = client.put(
        "/api/admin/settings",
        headers=_headers(csrf),
        json={"purposes": {"judge": {"api_key": secret}}},
    )
    assert secret not in r.text
    assert r.json()["settings"]["purposes"]["judge"]["api_key_set"] is True
    g = client.get("/api/admin/settings", headers=_headers(csrf))
    assert secret not in g.text
    assert g.json()["purposes"]["judge"]["api_key_set"] is True


def test_embedding_change_prompts_index_rebuild(tmp_path: Path) -> None:
    client, csrf = _client(tmp_path)
    r = client.put(
        "/api/admin/settings",
        headers=_headers(csrf),
        json={"purposes": {"embedding": {"model": "emb-v3", "base_url": "http://127.0.0.1:1/v1"}}},
    )
    assert r.status_code == 200, r.text
    warnings = r.json().get("warnings") or []
    assert any("重建" in w and "索引" in w for w in warnings)
    # chat 变更不带索引重建提示
    r2 = client.put(
        "/api/admin/settings",
        headers=_headers(csrf),
        json={"purposes": {"chat": {"model": "chat-v3"}}},
    )
    assert not any("重建" in w for w in (r2.json().get("warnings") or []))
