"""C05/J1：单 ask 载荷 run/result_id 收敛测试。

回执约束：顶层 answer_result_id；facts/result_evidence/work_package/chart 统一；
tool_summaries role=answer（保留 result_id）/supporting（related_result_id 保留值）；
载荷里 result_id 恰好 1 个；related_result_ids 去重有序、无丢 id；
ungrounded 无 id；缓存命中不新增；既有断言不回退。
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.data.fixtures import build_fixture
from aiyykf.main import create_app

PERIOD = {"start": "2026-02-01", "end": "2026-03-01"}


def tool_call(name: str, args: dict, call_id: str) -> ModelReply:
    return ModelReply(
        content=None,
        tool_calls=[
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
            }
        ],
        model="scripted",
    )


def text_reply(content: str) -> ModelReply:
    return ModelReply(content=content, model="scripted")


class ScriptedGateway(ModelGateway):
    def __init__(self, replies: list[ModelReply]) -> None:
        super().__init__(api_key="scripted")
        self._replies = list(replies)

    @property
    def is_stub(self) -> bool:
        return False

    def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:
        if not self._replies:
            raise AssertionError("scripted replies exhausted")
        return self._replies.pop(0)


def _app(tmp_path: Path) -> tuple[TestClient, str]:
    db = build_fixture("toy-lifecycle-v1", tmp_path).database_path
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    # This fixture contains global synthetic events; the test identity is global.
    conn = store._require_conn()
    conn.execute("UPDATE accounts SET data_scopes='CN-ALL' WHERE user_id='ops_east'")
    conn.commit()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.business_db_path = db
    app.state.dataset_id = "toy-lifecycle-v1"
    client = TestClient(app)
    login = client.post(
        "/api/auth/login", json={"username": "ops_east", "password": "demo-ops-east"}
    )
    assert login.status_code == 200, login.text
    return client, login.json()["csrf_token"]


def _ask(tmp_path: Path, monkeypatch, replies: list[ModelReply]) -> dict:
    client, csrf = _app(tmp_path)
    queue = list(replies)

    def scripted(self, messages, tool_schemas=None, *, deadline=None):
        if not queue:
            raise AssertionError("scripted replies exhausted")
        return queue.pop(0)

    monkeypatch.setattr(ModelGateway, "respond", scripted)
    r = client.post(
        "/api/analysis/ask",
        headers={"X-CSRF-Token": csrf},
        json={"question": "2月支付金额是多少？"},
    )
    assert r.status_code == 200, r.text
    return r.json()


def _walk(node, key: str) -> list:
    out: list = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key:
                out.append(v)
            out.extend(_walk(v, key))
    elif isinstance(node, list):
        for x in node:
            out.extend(_walk(x, key))
    return out


def _inner_summaries(body: dict) -> list[dict]:
    """tool_summaries 内层 JSON（probe 计数口径）。"""
    out = []
    for t in body.get("tool_summaries") or []:
        try:
            data = json.loads(t["summary"])
        except (TypeError, ValueError):
            data = {}
        out.append(data if isinstance(data, dict) else {})
    return out


def _payload_result_ids(body: dict) -> list:
    """载荷 result_id 全集：内层 summaries + facts（probe 同口径）。"""
    ids = [d.get("result_id") for d in _inner_summaries(body) if d.get("result_id")]
    fid = (body.get("facts") or {}).get("result_id")
    if fid:
        ids.append(fid)
    return ids


def _queries(*mids: str) -> list[ModelReply]:
    return [
        tool_call(
            "query_metrics",
            {"metric_ids": [mid], "period": dict(PERIOD)},
            f"call-{mid}",
        )
        for mid in mids
    ]


# ---------------------------------------------------------------------------
# 单查询 / 多查询 / ungrounded / 缓存命中
# ---------------------------------------------------------------------------


def test_single_query_yields_exactly_one_result_id(tmp_path: Path, monkeypatch) -> None:
    body = _ask(tmp_path, monkeypatch, _queries("M01") + [text_reply("结论摘要：详见查询结果。")])
    answer_id = body["answer_result_id"]
    assert answer_id
    ids = _payload_result_ids(body)
    assert set(ids) == {answer_id}  # 载荷 result_id 恰 1 个（去重）
    assert sum(1 for d in _inner_summaries(body) if d.get("result_id")) == 1  # 键恰 1 次
    assert body["facts"]["result_id"] == answer_id
    assert body["related_result_ids"] == []
    assert [t["role"] for t in body["tool_summaries"]].count("answer") == 1


def test_multi_query_converges_and_keeps_all_ids(tmp_path: Path, monkeypatch) -> None:
    """脚本化连发 4 次 query_metrics：载荷 result_id 恰 1 个、related=N-1、无丢 id。"""
    body = _ask(
        tmp_path,
        monkeypatch,
        _queries("M01", "M02", "M03", "M04") + [text_reply("结论摘要：详见查询结果。")],
    )
    answer_id = body["answer_result_id"]
    assert answer_id
    summaries = body["tool_summaries"]
    inners = _inner_summaries(body)
    # 内层 JSON 里 result_id 键恰好 1 个（锚点那次）
    assert sum(1 for d in inners if d.get("result_id")) == 1
    assert sum(1 for d in inners if d.get("result_id") == answer_id) == 1
    roles = [t["role"] for t in summaries]
    assert roles.count("answer") == 1
    related = body["related_result_ids"]
    assert len(related) == 3  # N-1
    # 一一对应无丢 id：锚点 + related == 全部 4 个原始 id
    all_ids = {answer_id, *related}
    assert len(all_ids) == 4
    per_item = [
        t.get("related_result_id") for t in summaries if t.get("related_result_id")
    ]
    assert sorted(per_item) == sorted(related)
    # 顶层 result_id 取值集合恰 1 个（facts 与 summaries 同值）
    assert set(_payload_result_ids(body)) == {answer_id}


def test_ungrounded_answer_has_no_ids(tmp_path: Path, monkeypatch) -> None:
    body = _ask(tmp_path, monkeypatch, [text_reply("2 月支付金额是 30000 分。")])
    assert body["state"] == "ungrounded"
    assert not body["answer_result_id"]
    assert _payload_result_ids(body) == []
    assert body["related_result_ids"] == []


def test_cache_hit_adds_no_new_id(tmp_path: Path, monkeypatch) -> None:
    """同 spec 连发两次 → 缓存命中复用同 id：related 不新增。"""
    body = _ask(
        tmp_path,
        monkeypatch,
        _queries("M01", "M01") + [text_reply("结论摘要：详见查询结果。")],
    )
    answer_id = body["answer_result_id"]
    assert answer_id
    assert body["related_result_ids"] == []  # 无新 id
    assert set(_payload_result_ids(body)) == {answer_id}
    assert sum(1 for t in body["tool_summaries"] if t.get("role") == "answer") == 1
    # 值保留：缓存命中那条以 related_result_id 保留同 id（审计不丢）
    supporting = [t for t in body["tool_summaries"] if t.get("role") == "supporting"]
    assert [t["related_result_id"] for t in supporting] == [answer_id]


# ---------------------------------------------------------------------------
# 结构一致性：统一 answer_result_id；既有断言不回退
# ---------------------------------------------------------------------------


def test_facts_evidence_workpackage_share_answer_result_id(tmp_path: Path, monkeypatch) -> None:
    body = _ask(tmp_path, monkeypatch, _queries("M01") + [text_reply("结论摘要：详见查询结果。")])
    answer_id = body["answer_result_id"]
    assert body["facts"]["result_id"] == answer_id
    assert body["work_package"]["run_id"] == answer_id
    chart = body["work_package"].get("chart")
    if chart is not None:
        assert chart["run_id"] == answer_id
    # result_evidence 是结构化投影（无 id 键），存在即可 —— 既有断言不回退
    assert "queried_at" in body["result_evidence"]


def test_payload_shape_has_new_fields_and_keeps_old(tmp_path: Path, monkeypatch) -> None:
    body = _ask(tmp_path, monkeypatch, _queries("M01") + [text_reply("结论摘要：详见查询结果。")])
    for key in ("answer_result_id", "related_result_ids", "state", "answer", "facts", "tool_summaries"):
        assert key in body, key
    for t in body["tool_summaries"]:
        assert t["role"] in ("answer", "supporting")
        assert "summary" in t and "tool" in t
