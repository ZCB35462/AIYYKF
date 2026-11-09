"""M0-P01 历史访问依赖：旧/缺依赖历史失败关闭（计划 14 P01、12 §2.1/§4）。

覆盖：old/blank access_json、grant_revision 变化、跨地区数据、文档被撤下、
他人记录、旧 JSON 解析失败。硬约束：旧记录**不返回旧内容、也绝不删除**，
只隐藏内容/409 HISTORY_REAUTH_REQUIRED；同权限新记录可读；撤权后不可恢复。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aiyykf.core.history_access import (
    ThreadAccess,
    parse_thread_access,
    require_thread_access,
)
from aiyykf.core.identity import AccessDenied, AccountStore, Identity
from aiyykf.core.settings import Settings
from aiyykf.main import create_app

REAUTH = "HISTORY_REAUTH_REQUIRED"
QUESTION = "2月支付金额是多少？"
ANSWER = "答案 300.00 元"


# ---------- 单元：require_thread_access 失败关闭 ----------


@pytest.mark.parametrize("access", [None, ThreadAccess(grant_revision=1)])
def test_unverifiable_history_is_not_readable(access) -> None:
    """缺依赖/旧 access 一律拒绝（12 §4 样例语义）。"""
    with pytest.raises(AccessDenied) as exc:
        require_thread_access(access, Identity(user_id="u", grant_revision=1))
    assert exc.value.code == REAUTH


def test_permission_revision_change_invalidates_old_answer() -> None:
    access = ThreadAccess(grant_revision=1, dependencies_complete=True)
    with pytest.raises(AccessDenied) as exc:
        require_thread_access(access, Identity(user_id="u", grant_revision=2))
    assert exc.value.code == REAUTH


def test_same_grant_with_complete_dependencies_is_readable() -> None:
    access = ThreadAccess(
        grant_revision=3, data_scopes=["CN-EAST"], dependencies_complete=True
    )
    require_thread_access(
        access,
        Identity(user_id="u", grant_revision=3, data_scopes=frozenset({"CN-EAST"})),
    )


def test_cross_region_history_requires_current_scope() -> None:
    """跨地区数据：历史范围不在当前范围内 → 拒绝。"""
    access = ThreadAccess(
        grant_revision=1, data_scopes=["CN-EAST"], dependencies_complete=True
    )
    with pytest.raises(AccessDenied):
        require_thread_access(
            access,
            Identity(user_id="u", grant_revision=1, data_scopes=frozenset({"CN-WEST"})),
        )


def test_all_scope_identity_may_read_region_history() -> None:
    access = ThreadAccess(
        grant_revision=1, data_scopes=["CN-EAST"], dependencies_complete=True
    )
    require_thread_access(
        access,
        Identity(user_id="u", grant_revision=1, data_scopes=frozenset({"CN-ALL"})),
    )


def test_withdrawn_document_blocks_history() -> None:
    """文档被撤下/不可核验：readable 集合缺失或不含依赖文档 → 拒绝。"""
    access = ThreadAccess(
        grant_revision=1,
        document_keys=["doc:policy-1"],
        dependencies_complete=True,
    )
    identity = Identity(user_id="u", grant_revision=1, doc_scopes=frozenset({"*"}))
    require_thread_access(access, identity, readable_document_keys={"doc:policy-1"})
    for readable in (set(), None, {"doc:other"}):
        with pytest.raises(AccessDenied) as exc:
            require_thread_access(access, identity, readable_document_keys=readable)
        assert exc.value.code == REAUTH


def test_parse_thread_access_treats_blank_and_broken_json_as_legacy() -> None:
    """旧 JSON 解析失败/空串 → None（旧不可核验数据），失败关闭、不抛异常。"""
    assert parse_thread_access(None) is None
    assert parse_thread_access("") is None
    assert parse_thread_access("   ") is None
    assert parse_thread_access("{not json") is None
    assert parse_thread_access('{"grant_revision": "x"}') is None
    assert parse_thread_access('{"grant_revision": 1, "unknown": true}') is None
    ok = parse_thread_access('{"grant_revision": 4, "dependencies_complete": true}')
    assert ok is not None
    assert ok.grant_revision == 4
    assert ok.dependencies_complete is True


# ---------- 接口/存储：旧记录不返回但也不删除 ----------


def _app(tmp_path: Path) -> tuple[TestClient, AccountStore]:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    return TestClient(app), store


def _login(client: TestClient, username: str) -> str:
    passwords = {"ops_east": "demo-ops-east", "ops_west": "demo-ops-west"}
    r = client.post(
        "/api/auth/login",
        json={"username": username, "password": passwords[username]},
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _record(
    store: AccountStore,
    *,
    thread_id: str,
    user_id: str = "ops_east",
    workspace: str = "analysis",
    access: ThreadAccess | None = None,
) -> None:
    store.record_thread(
        thread_id=thread_id,
        user_id=user_id,
        workspace=workspace,
        title="会话标题",
        question=QUESTION,
        answer=ANSWER,
        state="completed",
        dataset_id="toy-lifecycle-v1",
        access=access,
    )


def _insert_raw(store: AccountStore, *, thread_id: str, access_json: str) -> None:
    """直接插一行模拟迁移前旧数据（不回填假权限）。"""
    conn = store._require_conn()
    conn.execute(
        """
        INSERT INTO threads(thread_id, user_id, workspace, title, question, answer, state, dataset_id, access_json)
        VALUES (?,?,?,?,?,?,?,?,?)
        """,
        (
            thread_id,
            "ops_east",
            "analysis",
            "旧标题",
            "旧问题原文",
            "旧答案 SECRET-300",
            "completed",
            "toy-lifecycle-v1",
            access_json,
        ),
    )
    conn.commit()


def test_legacy_blank_access_json_is_not_returned_but_not_deleted(tmp_path: Path) -> None:
    client, store = _app(tmp_path)
    _insert_raw(store, thread_id="th-legacy", access_json="")
    _login(client, "ops_east")

    listing = client.get("/api/threads")
    assert listing.status_code == 200, listing.text
    entry = next(
        t for t in listing.json()["threads"] if t["thread_id"] == "th-legacy"
    )
    assert entry["title"] == "历史需要重新核验"
    assert entry["question"] == ""
    assert entry.get("needs_reauth") is True
    assert "旧问题原文" not in listing.text
    assert "旧答案" not in listing.text

    detail = client.get("/api/threads/th-legacy")
    assert detail.status_code == 409, detail.text
    assert detail.json()["error"]["code"] == REAUTH
    assert "旧答案" not in detail.text
    assert "旧问题原文" not in detail.text

    restore = client.post("/api/threads/th-legacy/restore")
    assert restore.status_code == 409, restore.text
    assert restore.json()["error"]["code"] == REAUTH

    # 不删除：旧记录原样留在库里
    row = store.get_thread("th-legacy", "ops_east")
    assert row is not None
    assert row["question"] == "旧问题原文"
    assert row["answer"] == "旧答案 SECRET-300"


def test_unparseable_access_json_is_not_returned_but_not_deleted(tmp_path: Path) -> None:
    client, store = _app(tmp_path)
    _insert_raw(store, thread_id="th-broken", access_json="{oops")
    _login(client, "ops_east")

    detail = client.get("/api/threads/th-broken")
    assert detail.status_code == 409, detail.text
    assert detail.json()["error"]["code"] == REAUTH
    assert "旧答案" not in detail.text

    listing = client.get("/api/threads").text
    assert "旧问题原文" not in listing

    row = store.get_thread("th-broken", "ops_east")
    assert row is not None
    assert row["access_json"] == "{oops"  # 原样保留、不删除


def test_grant_revision_change_blocks_old_record(tmp_path: Path) -> None:
    client, store = _app(tmp_path)
    _record(
        store,
        thread_id="th-rev",
        access=ThreadAccess(grant_revision=1, dependencies_complete=True),
    )
    _login(client, "ops_east")
    assert client.get("/api/threads/th-rev").status_code == 200

    conn = store._require_conn()
    conn.execute(
        "UPDATE accounts SET grant_revision=grant_revision+1 WHERE user_id='ops_east'"
    )
    conn.commit()
    assert store.current_grant_revision("ops_east") == 2

    _login(client, "ops_east")  # 权限修订变化后重新登录
    detail = client.get("/api/threads/th-rev")
    assert detail.status_code == 409, detail.text
    assert detail.json()["error"]["code"] == REAUTH
    assert store.get_thread("th-rev", "ops_east") is not None  # 不删除


def test_cross_region_record_detail_is_denied(tmp_path: Path) -> None:
    client, store = _app(tmp_path)
    _record(
        store,
        thread_id="th-east",
        user_id="ops_west",
        access=ThreadAccess(
            grant_revision=1, data_scopes=["CN-EAST"], dependencies_complete=True
        ),
    )
    _login(client, "ops_west")  # 当前只有 CN-WEST
    detail = client.get("/api/threads/th-east")
    assert detail.status_code == 409, detail.text
    assert detail.json()["error"]["code"] == REAUTH


def test_document_dependent_record_denied_when_docs_unreadable(tmp_path: Path) -> None:
    client, store = _app(tmp_path)
    _record(
        store,
        thread_id="th-doc",
        access=ThreadAccess(
            grant_revision=1,
            document_keys=["doc:policy-1"],
            dependencies_complete=True,
        ),
    )
    _login(client, "ops_east")
    detail = client.get("/api/threads/th-doc")
    assert detail.status_code == 409, detail.text
    assert detail.json()["error"]["code"] == REAUTH
    assert store.get_thread("th-doc", "ops_east") is not None  # 不删除


def test_same_permission_new_record_is_readable(tmp_path: Path) -> None:
    client, store = _app(tmp_path)
    _record(
        store,
        thread_id="th-ok",
        access=ThreadAccess(
            grant_revision=1, data_scopes=["CN-EAST"], dependencies_complete=True
        ),
    )
    _login(client, "ops_east")
    detail = client.get("/api/threads/th-ok")
    assert detail.status_code == 200, detail.text
    body = detail.json()["thread"]
    assert body["question"] == QUESTION
    assert body["answer"] == ANSWER
    assert "access_json" not in body


def test_analysis_record_without_access_is_readable_under_same_grants(
    tmp_path: Path,
) -> None:
    """调用方未传 access 时，analysis 记录按记录时身份合成可核验依赖。"""
    client, store = _app(tmp_path)
    _record(store, thread_id="th-synth")
    _login(client, "ops_east")
    detail = client.get("/api/threads/th-synth")
    assert detail.status_code == 200, detail.text
    assert detail.json()["thread"]["answer"] == ANSWER


def test_knowledge_record_without_document_dependencies_fails_closed(
    tmp_path: Path,
) -> None:
    """知识记录的 document_keys 未登记（K02/K04 未接线）→ 失败关闭、不删除。"""
    client, store = _app(tmp_path)
    _record(store, thread_id="th-kn", workspace="knowledge")
    _login(client, "ops_east")
    detail = client.get("/api/threads/th-kn")
    assert detail.status_code == 409, detail.text
    assert detail.json()["error"]["code"] == REAUTH
    assert store.get_thread("th-kn", "ops_east") is not None  # 不删除


def test_runs_view_hides_question_prefix_for_unverified_records(
    tmp_path: Path,
) -> None:
    """运行视图不得露 question 前 40 字：未核验记录统一显示「历史需要重新核验」。"""
    client, store = _app(tmp_path)
    _insert_raw(store, thread_id="th-legacy", access_json="")
    _login(client, "ops_east")

    listing = client.get("/api/runs")
    assert listing.status_code == 200, listing.text
    entry = next(r for r in listing.json()["runs"] if r["run_id"] == "th-legacy")
    assert entry["current_action"] == "历史需要重新核验"
    assert "旧问题原文" not in listing.text

    detail = client.get("/api/runs/th-legacy")
    assert detail.status_code == 200, detail.text
    assert detail.json()["current_action"] == "历史需要重新核验"
    assert "旧问题原文" not in detail.text


def test_other_users_record_is_404(tmp_path: Path) -> None:
    client, store = _app(tmp_path)
    _record(
        store,
        thread_id="th-mine",
        access=ThreadAccess(
            grant_revision=1, data_scopes=["CN-EAST"], dependencies_complete=True
        ),
    )
    _login(client, "ops_west")
    assert client.get("/api/threads/th-mine").status_code == 404
    assert client.post("/api/threads/th-mine/restore").status_code == 404
    listing = client.get("/api/threads").json()["threads"]
    assert all(t["thread_id"] != "th-mine" for t in listing)
