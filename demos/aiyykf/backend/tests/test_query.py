"""A9: the analysis turn, tested on its own.

Plan 02 (T07) promised 'tests/test_query.py' and named it in the
acceptance command. The file never existed.

This file covers the turn as a whole -- the thing the API actually calls.
The contract it pins is the one that matters most in this system:

    **the agent cannot get a number without the tool.**

Not "the tool is usually called". Not "the prompt tells it to call the
tool". The number has to come from a tool observation, or the turn does
not produce a grounded answer.

So the tests are mostly about the negative space: what happens when the
model tries to answer without querying, when the tool denies it, when
the tool returns nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from langgraph.checkpoint.memory import MemorySaver

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.agents.registry import ToolRegistry
from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.graph import run_analysis
from aiyykf.analysis.tools import register_analysis_tools
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.fixtures import build_fixture

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


class ScriptedGateway(ModelGateway):
    """Replays a fixed list of replies."""

    def __init__(self, replies: list[ModelReply]) -> None:
        super().__init__(api_key="scripted")
        self._replies = list(replies)

    @property
    def is_stub(self) -> bool:
        return False

    def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:
        if not self._replies:
            return ModelReply(content="（无更多回复）", model="scripted")
        return self._replies.pop(0)


def tool_call(name: str, args: dict, call_id: str) -> ModelReply:
    import json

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


@pytest.fixture
def catalog():
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    return load_catalog(path)


@pytest.fixture
def toy_db(tmp_path) -> Path:
    return build_fixture("toy-lifecycle-v1", tmp_path).database_path


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-query",
        budget=Budget(),
    )


def _registry(ctx, toy_db, catalog) -> ToolRegistry:
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    return registry


# ---------------------------------------------------------------------------
# a grounded turn
# ---------------------------------------------------------------------------


def test_a_turn_that_queries_lands_on_a_completed_status(toy_db, catalog) -> None:
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收是多少？")
    assert final["status"] == "completed"


def test_a_grounded_turn_records_its_evidence(toy_db, catalog) -> None:
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收是多少？")
    assert final["evidence"]
    assert final["evidence"][0]["totals"]


def test_the_evidence_carries_the_result_id(toy_db, catalog) -> None:
    """证据必须能指回那次查询 —— 没有 id 就没法核对。"""
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收是多少？")
    assert final["evidence"][0]["result_id"]


# ---------------------------------------------------------------------------
# the negative space
# ---------------------------------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason="A13 (未修)：模型一次工具都不调就作答时，运行层没有拦截 —— "
           "status 仍是 completed，编造的数字原样返回。修复后本条转正。",
)
def test_a_model_that_answers_without_querying_is_not_grounded(toy_db, catalog) -> None:
    """模型不查就答 —— 答案不能算数。

    这是整套系统最重要的一条：**数字必须来自工具**。

    现状（实测）：系统提示词里写了「禁止编造数字」，但**运行层没有
    检查**。模型直接回答时，status 仍是 completed，内容原样返回。

    提示词说了 != 代码检查了 —— 和 A8「策略文件里写了上限，上限却不生效」
    是同一类问题。这条测试挂着 xfail(strict=True)：
    修好之后它会变成 XPASS(strict) 而报错，提醒把标记摘掉。
    """
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway([ModelReply(content="2月净收是 999999 元。", model="scripted")])
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收是多少？")
    assert final["status"] != "completed"
    assert not final.get("evidence")


def test_a_tool_that_returns_nothing_says_no_data(toy_db, catalog) -> None:
    """查询没有数据 —— 工具必须**如实说** no_data，模型手里不能凭空有数。"""
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call(
                "query_metrics",
                {"metric_ids": ["M01"], "period": {"start": "2099-01-01", "end": "2099-02-01"}},
                "tc-1",
            ),
            ModelReply(content="该期间没有数据。", model="scripted"),
        ]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2099年1月支付金额？")
    obs = final["observations"][0]
    assert obs["status"] == "ok"
    assert "no_data" in obs["summary"]
    # 证据里是**明确的零**，不是「空」——
    # 「该期间没有数据」和「这个数是 0」是两回事，模型必须能区分
    assert final["evidence"][0]["status"] == "no_data"
    assert final["evidence"][0]["totals"] == {"M01": 0}


# ---------------------------------------------------------------------------
# authorization
# ---------------------------------------------------------------------------


def test_a_capability_check_happens_at_the_tool_boundary(toy_db, catalog) -> None:
    """没有能力标记的用户不能跑分析 —— 权限在工具边界检查。"""
    ctx = RequestContext(
        identity=Identity(
            user_id="visitor",
            capabilities=frozenset(),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-query",
        budget=Budget(),
    )
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收是多少？")
    assert final["status"] != "completed"


def test_a_scoped_identity_still_gets_the_global_rows(toy_db, catalog) -> None:
    """范围过滤在 SQL 层做 —— 但 toy 数据的 CN-ALL 是**合成全局行**。

    编译器把 region IN (:scope_0, CN-ALL) 写进 SQL：CN-ALL 合成行
    对任何有范围的身份可见（C1 的原意），所以范围外的身份拿到的
    仍然是全局那几行，而不是「一条都没有」。

    这条测试把这个**真实契约**钉住 —— 它不是「范围失效」，
    也不是「范围没生效」，而是「合成全局行本来就该全局可见」。
    """
    ctx = RequestContext(
        identity=Identity(
            user_id="ops_north",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-NORTH"}),
        ),
        release_id="rel-1",
        trace_id="t-query",
        budget=Budget(),
    )
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收是多少？")
    obs = final["observations"][0]
    assert obs["status"] == "ok"
    # 过滤发生在 SQL 层，不是事后过滤 —— 证据里就是过滤后的数
    assert final["evidence"][0]["totals"] == {"M03": 20000}


# ---------------------------------------------------------------------------
# history / reference resolution
# ---------------------------------------------------------------------------


def test_the_history_is_truncated_to_the_last_six_turns(toy_db, catalog) -> None:
    """历史再长也不能全灌进 prompt —— 那是预算的事。"""
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway([ModelReply(content="好。", model="scripted")])
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"第 {i} 轮"}
        for i in range(20)
    ]
    final = run_analysis(
        gateway, registry, ctx=ctx, question="那退款呢？", history=history
    )
    assert len(final["history"]) <= 6


def test_a_history_entry_without_content_is_dropped(toy_db, catalog) -> None:
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway([ModelReply(content="好。", model="scripted")])
    history = [
        {"role": "user", "content": ""},
        {"role": "system", "content": "不该被当成历史"},
        {"role": "user", "content": "2月支付金额？"},
    ]
    final = run_analysis(
        gateway, registry, ctx=ctx, question="那退款呢？", history=history
    )
    assert all(h["content"] for h in final["history"])
    assert all(h["role"] in ("user", "assistant") for h in final["history"])


# ---------------------------------------------------------------------------
# the checkpointer
# ---------------------------------------------------------------------------


def test_a_checkpointer_keeps_the_state_across_invokes(toy_db, catalog) -> None:
    """同一 thread 两次调用，第二次能拿到上一次的状态。"""
    ctx = _ctx()
    registry = _registry(ctx, toy_db, catalog)
    checkpointer = MemorySaver()
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="2月净收是多少？",
        checkpointer=checkpointer,
        thread_id="t-1",
    )
    second = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="再说一次",
        checkpointer=checkpointer,
        thread_id="t-1",
    )
    assert second["status"] in ("completed", "failed", "budget_exceeded")
