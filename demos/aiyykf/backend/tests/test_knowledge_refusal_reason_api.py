"""T55：**拒答要给出「哪种拒答」** —— 前端已经能区分，接口层之前把它丢了。

前端 `KnowledgePage.tsx` 里有完整的拒答分流：

- `no_candidate_retrieved` → 「没检索到适用条款」 → 用户该**换关键词**
- `insufficient_relevance` → 「检索到了但相关性不足」 → **我们**的召回问题

前端甚至有 `refusal-reason` 这个 testid 专门渲染它。

**但接口层从来没把这个字段传出去。**

`answer_policy_question` 认真分好了两种拒答，
`api/knowledge.py` 组装响应时**只挑了 `answer/citations/retrieved/mode`** ——
`refusal_reason` 和 `refusal_detail` **直接掉了**。

后果：**前端那个分支永远进不去**，两种拒答在用户眼里长得一模一样，
都只是「无法回答」。**前端做对了，接口层把它作废了。**

这和 A17 是同一个病的另一个长相：
**「字段存在于契约里」不等于「它有实现」**（T36）。

修法：接口层把两个字段**原样透传**。
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aiyykf.core.identity import AccountStore
from aiyykf.core.settings import Settings
from aiyykf.main import create_app

CORPUS_DIR = Path(__file__).resolve().parents[2] / "assets" / "reviewed-corpus"


def _client(tmp_path: Path) -> TestClient:
    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    settings = Settings.for_test(tmp_path, dependencies_ready=True)
    app = create_app(settings, account_store=store)
    app.state.corpus_dir = CORPUS_DIR
    return TestClient(app)


def _ask(client: TestClient, question: str) -> dict:
    csrf = client.post(
        "/api/auth/login",
        json={"username": "ops_east", "password": "demo-ops-east"},
    ).json()["csrf_token"]
    r = client.post(
        "/api/knowledge/ask",
        json={"question": question, "use_real_model": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_the_api_passes_the_refusal_reason_through(tmp_path: Path) -> None:
    """**拒答理由必须到达用户** —— 前端已经写好了分流逻辑。"""
    out = _ask(_client(tmp_path), "完全不相关的量子力学引力的本质是什么？")
    assert out["mode"] == "no_answer"
    assert out["refusal_reason"] == "insufficient_relevance"


def test_the_refusal_detail_carries_an_actionable_hint(tmp_path: Path) -> None:
    """**拒答要说用户下一步该干什么** —— 不是只说「不能答」。"""
    out = _ask(_client(tmp_path), "完全不相关的量子力学引力的本质是什么？")
    detail = out["refusal_detail"]
    assert detail["hint"], detail
    # **提示要指向「召回/排序问题」，而不是让用户白改措辞**
    assert "召回" in detail["hint"] or "排序" in detail["hint"], detail["hint"]
    # 还要带上可核对的数字
    assert detail["candidate_count"] >= 0
    assert "coverage_floor" in detail


def test_an_answered_question_has_no_refusal_reason(tmp_path: Path) -> None:
    """**答了就不该带拒答理由** —— 字段不能是「永远有值」。"""
    out = _ask(_client(tmp_path), "请病假连续两天需要什么材料？")
    assert out["mode"] == "answered"
    assert out["refusal_reason"] is None


def test_the_two_refusal_kinds_are_distinguishable(tmp_path: Path) -> None:
    """**两种拒答必须长得不一样** —— 否则分流就没意义。

    「压根没检索到」→ 用户换关键词；
    「检索到了但不够相关」→ 我们改召回。
    """
    out = _ask(_client(tmp_path), "完全不相关的量子力学引力的本质是什么？")
    assert out["refusal_reason"] in (
        "no_candidate_retrieved",
        "insufficient_relevance",
    )
    assert out["refusal_detail"]["hint"] != ""
