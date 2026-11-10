"""P7-E 第二条静默失败路径 fail-loud（state=failed / answer 空 / error=null）。

回执约束：任何最终答案为空都必须 fail-loud（MODEL_EMPTY_ANSWER / MODEL_NO_ANSWER +
retryable=true）；/api/analysis/ask 顶层暴露 error_code/retryable；thread 记录含
error_code/retryable（可空、向后兼容）；错误码不泄漏内部信息；非空答案不受影响。
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.agents.registry import ToolRegistry
from aiyykf.analysis.graph import run_analysis
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccountStore, Identity
from aiyykf.core.settings import Budget, Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app


class ScriptedGateway(ModelGateway):
    """Test double：按脚本出应答；不触发任何真实网络调用。"""

    def __init__(self, replies: list[ModelReply]) -> None:
        super().__init__(api_key="scripted")
        self._replies = list(replies)

    @property
    def is_stub(self) -> bool:
        return False

    def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:
        if not self._replies:
            raise AssertionError("ScriptedGateway ran out of replies")
        return self._replies.pop(0)


def make_ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-fail-loud",
        budget=Budget(),
    )


# ---------------------------------------------------------------------------
# graph 层：失败/空产出的稳定错误码
# ---------------------------------------------------------------------------


def test_model_failure_is_fail_loud_with_no_answer_code() -> None:
    """failed 路径（回复不 ok）：error 兜底 + MODEL_NO_ANSWER + retryable。"""
    # F1-C：HTTP 500 是瞬时错误 → 有界重试 1 次；两次失败仍必须 fail-loud
    gw = ScriptedGateway([ModelReply(error="HTTP 500: upstream", model="scripted") for _ in range(2)])
    final = run_analysis(gw, ToolRegistry(), ctx=make_ctx(), question="2月支付金额是多少？")
    assert final["status"] == "failed"
    assert final["error_code"] == "MODEL_NO_ANSWER"
    assert final["retryable"] is True
    assert final["error"]  # 不再 error=null / 空文案
    assert not (final.get("content") or "").strip()


def test_empty_answer_keeps_empty_answer_code() -> None:
    """e01d018 路径补顶层错误码：MODEL_EMPTY_ANSWER + retryable。"""
    gw = ScriptedGateway(
        [ModelReply(content="", model="scripted") for _ in range(4)]
    )
    final = run_analysis(gw, ToolRegistry(), ctx=make_ctx(), question="2月支付金额是多少？")
    assert final["status"] == "empty_answer"
    assert final["error_code"] == "MODEL_EMPTY_ANSWER"
    assert final["retryable"] is True
    assert "MODEL_EMPTY_ANSWER" in final["error"]


def test_non_empty_answer_unaffected() -> None:
    """非空答案不受影响：无错误码、不标 retryable。"""
    gw = ScriptedGateway([ModelReply(content="分析完成，未发现异常波动。", model="scripted")])
    final = run_analysis(gw, ToolRegistry(), ctx=make_ctx(), question="2月支付金额是多少？")
    assert final["status"] == "completed"
    assert not (final.get("error_code") or "")
    assert not final.get("retryable")
    assert not (final.get("error") or "")


# ---------------------------------------------------------------------------
# API 层：顶层 error_code/retryable + thread 归因 + 不泄漏内部信息
# ---------------------------------------------------------------------------


def _app(tmp_path: Path) -> tuple[TestClient, AccountStore]:
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-ALL' WHERE user_id='ops_east'")
    conn.commit()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    return TestClient(app), store


def _login(client: TestClient) -> str:
    r = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def _patch_respond(monkeypatch, replies: list[ModelReply]) -> None:
    queue = list(replies)

    def scripted(self, messages, tool_schemas=None, *, deadline=None):
        if not queue:
            raise AssertionError("scripted replies exhausted")
        return queue.pop(0)

    monkeypatch.setattr(ModelGateway, "respond", scripted)


def test_ask_top_level_error_code_and_retryable(tmp_path: Path, monkeypatch) -> None:
    client, _ = _app(tmp_path)
    csrf = _login(client)
    # F1-C：HTTP 500 有界重试 1 次 → 脚本两次失败
    _patch_respond(
        monkeypatch,
        [ModelReply(error="HTTP 500: upstream", model="scripted") for _ in range(2)],
    )
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "failed"
    assert body["error_code"] == "MODEL_NO_ANSWER"  # 顶层暴露
    assert body["retryable"] is True
    assert body["error"]
    assert not (body.get("answer") or "").strip()


def test_ask_empty_answer_top_level_code(tmp_path: Path, monkeypatch) -> None:
    client, _ = _app(tmp_path)
    csrf = _login(client)
    _patch_respond(monkeypatch, [ModelReply(content="", model="scripted") for _ in range(4)])
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    body = r.json()
    assert body["state"] == "empty_answer"
    assert body["error_code"] == "MODEL_EMPTY_ANSWER"
    assert body["retryable"] is True


def test_thread_record_carries_error_attribution(tmp_path: Path, monkeypatch) -> None:
    client, store = _app(tmp_path)
    csrf = _login(client)
    # F1-C：HTTP 500 有界重试 1 次 → 脚本两次失败
    _patch_respond(
        monkeypatch,
        [ModelReply(error="HTTP 500: upstream", model="scripted") for _ in range(2)],
    )
    client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    rows = store.list_threads("ops_east", limit=5)
    assert rows, "thread 应已记录"
    row = rows[0]
    assert row["state"] == "failed"
    assert row["error_code"] == "MODEL_NO_ANSWER"  # 事后可归因
    assert int(row["retryable"] or 0) == 1


def test_error_payloads_do_not_leak_internals(tmp_path: Path, monkeypatch) -> None:
    client, _ = _app(tmp_path)
    csrf = _login(client)
    _patch_respond(
        monkeypatch,
        # F1-C：HTTP 500 有界重试 1 次 → 脚本两次失败
        [ModelReply(error="HTTP 500: boom at C:\\secret\\path\\model.py:42", model="scripted") for _ in range(2)],
    )
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    body = r.json()
    # 错误码是稳定 token，不带内部细节
    assert re.fullmatch(r"[A-Z_]+", body["error_code"] or "")
    # 响应不带堆栈/文件路径（网关 error 文本原样透出的是受控文案，无 Traceback）
    assert "Traceback" not in r.text
    assert "model.py" not in r.text


def test_thread_error_fields_nullable_for_old_records(tmp_path: Path) -> None:
    """向后兼容：旧记录（无归因字段）读取为 None，不报错。"""
    _, store = _app(tmp_path)
    store.record_thread(
        thread_id="legacy-1",
        user_id="ops_east",
        workspace="analysis",
        title="旧记录",
        question="旧问题",
        answer="旧答案",
        state="completed",
    )
    row = [r for r in store.list_threads("ops_east", limit=10) if r["thread_id"] == "legacy-1"][0]
    assert row["error_code"] is None
    assert row["retryable"] is None
