"""M0-K03：实际检索 profile 生效（候选→验证→发布，运行时只认活动发布）。

安全/可信需求（计划 14 Task K03）：
admin_settings 的 retrieval_config「只写未读」，保存的配置从未真正生效；
接线时旧保存值不得首次就自动改排序 —— 先冻结真实 E0-bm25 为基线，
候选保存不生效，验证 + 显式发布之后下一请求才按新参数检索，
重启与回滚都要与发布记录一致；E0/hash-v1 标演示非语义，
未配生产级 embedding 不宣称 bge-m3/语义检索生效。

覆盖（每条独立建库/建 runtime 状态）：
1. 基线冻结；2. 候选不生效；3. 旧保存值不自动启用；4. 发布后下一请求
fingerprint/参数/排序一致；5. 参数真的改变名次（可控短文档）；
6. 重启一致；7. 回滚一致；8. rrf_k 单一权威；9. 诚实标注；
10-11. HTTP 发布/回滚走发布服务治理（回归门禁 + revision CAS）。
"""

from __future__ import annotations

import inspect
import json
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import aiyykf.core.retrieval_settings as retrieval_settings
from aiyykf.core.retrieval_settings import (
    BASELINE_FINGERPRINT,
    BASELINE_PROFILE_ID,
    CANDIDATE_KEY,
    active_retrieval_release,
    config_fingerprint,
    load_candidate,
    load_retrieval_release_state,
    publish_retrieval_release,
    resolve_retrieval_profile,
    rollback_retrieval_release,
    save_candidate,
)
from aiyykf.core.runtime_config import RuntimeConfigStore
from aiyykf.knowledge.answer import _chunks_for, answer_policy_question
from aiyykf.knowledge.corpus import load_corpus
from aiyykf.knowledge.pipeline import PROFILE_E0, RetrievalProfile, hybrid_retrieve
from aiyykf.knowledge.splitters import Chunk

BACKEND = Path(__file__).resolve().parents[1]
CORPUS_DIR = BACKEND.parent / "assets" / "reviewed-corpus"

# Keep profile-release assertions independent from business-topic narrowing.
# The synthetic expense body still contains the distinctive “单据” terms.
QUESTION = "单据怎么填？"


class FakeProdEmbedding:
    profile_id = "fake-prod/v1"
    production_quality = True

    def embed(self, texts):
        out = []
        for t in texts:
            vec = [0.0] * 8
            for i, b in enumerate(t.encode("utf-8")):
                vec[i % 8] += float((b % 7) - 3)
            out.append(vec)
        return out


@pytest.fixture(autouse=True)
def _reset_active_release():
    """发布是进程级活动态 —— 每条测试后清掉，避免跨测试污染。"""
    yield
    retrieval_settings._ACTIVE = None


def _runtime(tmp_path: Path) -> RuntimeConfigStore:
    return RuntimeConfigStore(db_path=tmp_path / "var" / "app_state.sqlite")


def _chunk(chunk_id: str, text: str) -> Chunk:
    return Chunk(
        chunk_id=chunk_id, doc_id=chunk_id, text=text, start=0, end=len(text), ordinal=0
    )


def _write_corpus(root: Path) -> Path:
    """九类齐全的小语料（load_corpus 的完整性校验），含一条可命中的费用制度。"""
    root.mkdir(parents=True, exist_ok=True)
    bodies = {
        "expense": (
            "\n# 报销单据\n\n报销单据填写：报销单据须写明事由、金额与发票号。"
            "\n报销单据报销报销报销事项以费用制度为准。\n"
        ),
        "company": "\n# 公司\n\n公司总则条款。\n",
        "leave": "\n# 请假\n\n请假条款。\n",
        "attendance": "\n# 考勤\n\n考勤条款。\n",
        "procurement": "\n# 采购\n\n采购条款。\n",
        "warehouse": "\n# 仓储\n\n仓储条款。\n",
        "sales": "\n# 销售\n\n销售条款。\n",
        "aftersales": "\n# 售后\n\n售后条款。\n",
        "data": "\n# 数据\n\n数据条款。\n",
    }
    for category, body in bodies.items():
        (root / f"{category}.md").write_text(
            "\n".join(
                [
                    "---",
                    f"doc_id: POL-{category.upper()}-001",
                    'version: "1.0"',
                    f"title: 测试制度-{category}",
                    f"category: {category}",
                    "status: effective",
                    "effective_range: 2026-01-01/2026-12-31",
                    "applicability_event: 报销申请提交日",
                    "read_scopes:",
                    "  - employee",
                    "---",
                    body,
                ]
            ),
            encoding="utf-8",
        )
    return root


# ---------------------------------------------------------------------------
# 1. 基线冻结
# ---------------------------------------------------------------------------


def test_the_frozen_baseline_is_the_real_e0_bm25() -> None:
    """修复前的实际行为就是基线：E0-bm25 / bigram / k1=1.5 / b=0.75 / rrf_k=60。"""
    assert BASELINE_PROFILE_ID == "E0-bm25"
    assert BASELINE_FINGERPRINT == PROFILE_E0.param_fingerprint
    assert BASELINE_FINGERPRINT == (
        "mode=E0#embed=-#rerank=-#tok=bigram#k1=1.5#b=0.75"
        "#fusion=rrf#rrfk=60#norm=minmax#w=-#depth=0#topn=0"
    )


# ---------------------------------------------------------------------------
# 2. 候选保存不生效
# ---------------------------------------------------------------------------


def test_a_saved_candidate_never_changes_the_ranking(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    saved = save_candidate(runtime, {"bm25_k1": 100.0, "bm25_b": 0.0}, updated_by="admin")
    assert saved["effective"] is False
    assert load_candidate(runtime) == {"bm25_k1": 100.0, "bm25_b": 0.0}

    resolved = resolve_retrieval_profile(active_retrieval_release())
    assert resolved.source == "baseline"
    assert resolved.fingerprint == BASELINE_FINGERPRINT
    assert resolved.profile.bm25_k1 == 1.5

    corpus = _write_corpus(tmp_path / "corpus")
    out = answer_policy_question(QUESTION, corpus)
    base = answer_policy_question(QUESTION, corpus)
    assert [h["score"] for h in out["retrieved"]] == [h["score"] for h in base["retrieved"]]
    assert all(h["profile_id"] == "E0-bm25" for h in out["retrieved"])


# ---------------------------------------------------------------------------
# 3. 旧保存值不自动启用
# ---------------------------------------------------------------------------


def test_an_old_saved_value_is_not_auto_enabled(tmp_path: Path) -> None:
    """接线前就存在的 retrieval_config 旧值只算候选 —— 首次接线不许自动改排序。"""
    runtime = _runtime(tmp_path)
    runtime.set(CANDIDATE_KEY, json.dumps({"bm25_k1": 100.0, "bm25_b": 0.0}), updated_by="legacy")

    # 重启（重载持久化状态）后仍然没有活动发布 → 基线
    restored = load_retrieval_release_state(runtime)
    assert restored is None
    resolved = resolve_retrieval_profile(active_retrieval_release())
    assert resolved.source == "baseline"
    assert resolved.fingerprint == BASELINE_FINGERPRINT
    assert resolved.profile.bm25_k1 == 1.5


# ---------------------------------------------------------------------------
# 4. 发布后下一请求 fingerprint/参数/排序一致
# ---------------------------------------------------------------------------


def test_publish_takes_effect_on_the_next_request(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    corpus = _write_corpus(tmp_path / "corpus")
    config = {"bm25_k1": 100.0, "bm25_b": 0.0}
    fp = config_fingerprint(config)

    publish_retrieval_release(runtime, config, release_id="rel-1", released_by="admin")

    # 下一请求的解析：指纹/参数/来源都与发布记录一致，且连续两次解析一致
    resolved = resolve_retrieval_profile(active_retrieval_release())
    assert resolved.source == "release"
    assert resolved.release_id == "rel-1"
    assert resolved.fingerprint == fp
    assert resolved.profile.bm25_k1 == 100.0 and resolved.profile.bm25_b == 0.0
    again = resolve_retrieval_profile(active_retrieval_release())
    assert (again.fingerprint, again.profile) == (resolved.fingerprint, resolved.profile)

    # 实际检索按发布参数执行：分数与基线不同，且与解析出的 profile 排序一致
    out = answer_policy_question(QUESTION, corpus)
    expected = hybrid_retrieve(
        QUESTION, _chunks_for(load_corpus(corpus)), resolved.profile, k=5
    )
    assert [(h["chunk_id"], round(h["score"], 6)) for h in out["retrieved"]] == [
        (h.chunk_id, round(h.score, 6)) for h in expected
    ], "下一请求的排序必须与解析出的发布参数一致"
    base_hits = hybrid_retrieve(QUESTION, _chunks_for(load_corpus(corpus)), PROFILE_E0, k=5)
    assert [round(h["score"], 6) for h in out["retrieved"]] != [
        round(h.score, 6) for h in base_hits
    ], "发布参数必须真的改变分数 —— 否则发布是假生效"


# ---------------------------------------------------------------------------
# 5. 参数真的改变名次（可控短文档）
# ---------------------------------------------------------------------------


def test_released_parameters_change_the_ranking_on_controlled_docs() -> None:
    """可控短文档：拉长的高 tf 文档 vs 短文档 —— k1/b 改变必须真的换名次。"""
    long_doc = _chunk("long", "报销。说明说明说明说明说明说明说明说明说明说明。报销。报销。")
    short_doc = _chunk("short", "报销。")
    chunks = [long_doc, short_doc]

    base_order = [h.chunk_id for h in hybrid_retrieve("报销", chunks, PROFILE_E0, k=2)]
    forced = RetrievalProfile(mode="E0", bm25_k1=100.0, bm25_b=0.0)
    forced_order = [h.chunk_id for h in hybrid_retrieve("报销", chunks, forced, k=2)]
    assert base_order != forced_order, "改 k1/b 没有改变名次 —— 参数没生效或用例不可分"


# ---------------------------------------------------------------------------
# 6. 重启一致
# ---------------------------------------------------------------------------


def test_restart_resolves_the_same_published_profile(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    config = {"bm25_k1": 100.0, "bm25_b": 0.0}
    publish_retrieval_release(runtime, config, release_id="rel-1", released_by="admin")
    before = resolve_retrieval_profile(active_retrieval_release())

    # 重启：进程内活动态清空，从持久化记录恢复（新 store 实例同库）
    retrieval_settings._ACTIVE = None
    fresh = RuntimeConfigStore(db_path=tmp_path / "var" / "app_state.sqlite")
    restored = load_retrieval_release_state(fresh)
    assert restored is not None
    after = resolve_retrieval_profile(active_retrieval_release())
    assert after.fingerprint == before.fingerprint
    assert after.profile == before.profile
    assert after.source == before.source == "release"


# ---------------------------------------------------------------------------
# 7. 回滚一致
# ---------------------------------------------------------------------------


def test_rollback_restores_the_previous_profile_then_the_baseline(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)
    publish_retrieval_release(
        runtime, {"bm25_k1": 100.0, "bm25_b": 0.0}, release_id="rel-1", released_by="admin"
    )
    fp1 = resolve_retrieval_profile(active_retrieval_release()).fingerprint
    publish_retrieval_release(
        runtime, {"bm25_k1": 0.01, "bm25_b": 0.99}, release_id="rel-2", released_by="admin"
    )
    fp2 = resolve_retrieval_profile(active_retrieval_release()).fingerprint
    assert fp1 != fp2

    prev = rollback_retrieval_release(runtime)
    assert prev is not None and prev.release_id == "rel-1"
    rolled = resolve_retrieval_profile(active_retrieval_release())
    assert rolled.fingerprint == fp1, "回滚必须回到上一次发布，而不是别的配置"

    baseline = rollback_retrieval_release(runtime)
    assert baseline is None
    final = resolve_retrieval_profile(active_retrieval_release())
    assert final.fingerprint == BASELINE_FINGERPRINT and final.source == "baseline"


# ---------------------------------------------------------------------------
# 8. rrf_k 单一权威
# ---------------------------------------------------------------------------


def test_rrf_k_has_a_single_authority() -> None:
    """pipeline 里 rrf_k 曾是双源（kwarg 默认 60 盖过 profile.rrf_k）——
    调参扫描的 rrf_k 根本没生效。现在 profile 是唯一权威。"""
    from aiyykf.knowledge.embeddings import HashEmbeddingProvider

    sig = inspect.signature(hybrid_retrieve)
    assert "rrf_k" not in sig.parameters, "hybrid_retrieve 不该再有第二权威的 rrf_k 参数"

    chunks = [_chunk("a", "报销 报销 说明"), _chunk("b", "报销 标准 细则 说明")]
    p_small = RetrievalProfile(mode="E2", embedding_profile="hash-v1", rrf_k=1)
    p_big = RetrievalProfile(mode="E2", embedding_profile="hash-v1", rrf_k=60)
    s_small = [round(h.score, 6) for h in hybrid_retrieve("报销", chunks, p_small, k=2, embedding_provider=HashEmbeddingProvider())]
    s_big = [round(h.score, 6) for h in hybrid_retrieve("报销", chunks, p_big, k=2, embedding_provider=HashEmbeddingProvider())]
    assert s_small != s_big, "profile.rrf_k 没有生效 —— rrf_k 仍是双源"


# ---------------------------------------------------------------------------
# 9. 诚实标注（E0/hash-v1 演示非语义；未配真实 embedding 不宣称 bge-m3）
# ---------------------------------------------------------------------------


def test_demo_semantics_and_embedding_claims_are_honest() -> None:
    from aiyykf.knowledge.embeddings import HashEmbeddingProvider

    base = resolve_retrieval_profile(None)
    assert base.demo_non_semantic is True, "E0 是词法演示，必须标非语义"
    assert base.embedding is None

    hashed = resolve_retrieval_profile(None, embedding_provider=HashEmbeddingProvider())
    assert hashed.demo_non_semantic is True, "hash-v1 不是语义检索"
    assert hashed.profile_id == "E0-bm25"

    prod = resolve_retrieval_profile(None, embedding_provider=FakeProdEmbedding())
    assert prod.demo_non_semantic is False
    assert prod.embedding == "fake-prod/v1"

    # 发布配置声明 bge-m3，但运行时没有生产级 embedding —— 不许宣称生效
    runtime_cfg = {"mode": "E2", "embedding_profile": "bge-m3", "rrf_k": 40}
    release = retrieval_settings.RetrievalRelease(
        fingerprint=config_fingerprint(runtime_cfg),
        config=runtime_cfg,
        release_id="rel-x",
        released_by="admin",
        released_at="2026-11-09T00:00:00+00:00",
    )
    claimed = resolve_retrieval_profile(release, embedding_provider=HashEmbeddingProvider())
    assert claimed.embedding is None, "未配真实 embedding 不得宣称 bge-m3 生效"
    assert claimed.profile_id == "E0-bm25"
    assert any("不宣称语义检索生效" in n for n in claimed.notes)
    assert claimed.demo_non_semantic is True


# ---------------------------------------------------------------------------
# 10-11. HTTP：发布/回滚走发布服务治理（回归门禁 + revision CAS）
# ---------------------------------------------------------------------------


def _client(tmp_path: Path) -> TestClient:
    from aiyykf.core.identity import AccountStore
    from aiyykf.core.settings import Settings
    from aiyykf.main import create_app

    store = AccountStore(db_path=tmp_path / "var" / "accounts.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    return TestClient(app)


def _login_admin(client: TestClient) -> str:
    r = client.post(
        "/api/auth/login", json={"username": "permission_admin", "password": "demo-admin"}
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def test_publish_over_http_is_blocked_by_the_regression_gate(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _login_admin(client)
    r = client.post(
        "/api/admin/settings/retrieval/publish",
        headers={"X-CSRF-Token": csrf},
        json={"expected_base_revision": 0, "config": {"tokenizer": "keyword"}},
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "REGRESSION_FAILED"
    # 被门禁挡住的配置不得生效
    view = client.get("/api/admin/settings", headers={"X-CSRF-Token": csrf}).json()
    assert view["retrieval"]["effective"]["source"] == "baseline"


def test_publish_and_rollback_over_http_use_release_governance(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    csrf = _login_admin(client)
    config = {"bm25_k1": 100.0, "bm25_b": 0.0}

    # revision CAS：错误的基线修订必须被拒
    r = client.post(
        "/api/admin/settings/retrieval/publish",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_base_revision": 99,
            "config": config,
            "max_regressions": 1000000,
            "min_score_delta": -1.0e9,
        },
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "REVISION_MISMATCH"

    r = client.post(
        "/api/admin/settings/retrieval/publish",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_base_revision": 0,
            "config": config,
            "max_regressions": 1000000,
            "min_score_delta": -1.0e9,
        },
    )
    assert r.status_code == 200, r.text

    view = client.get("/api/admin/settings", headers={"X-CSRF-Token": csrf}).json()
    eff = view["retrieval"]["effective"]
    assert eff["source"] == "release"
    assert eff["fingerprint"] == config_fingerprint(config)
    assert eff["release_id"]

    # 发布之后下一请求解析与视图一致
    resolved = resolve_retrieval_profile(active_retrieval_release())
    assert resolved.fingerprint == eff["fingerprint"]

    r = client.post(
        "/api/admin/settings/retrieval/rollback",
        headers={"X-CSRF-Token": csrf},
        json={"expected_base_revision": 1},
    )
    assert r.status_code == 200, r.text
    view = client.get("/api/admin/settings", headers={"X-CSRF-Token": csrf}).json()
    eff = view["retrieval"]["effective"]
    assert eff["source"] == "baseline"
    assert eff["fingerprint"] == BASELINE_FINGERPRINT
