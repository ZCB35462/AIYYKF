"""T07 analysis graph: observation-driven tool loop over query_metrics (真问真查).

The model picks tools, controlled execution runs, observations feed the next
decision. Forbidden: a fixed script that impersonates an Agent.

Oracle rule (from T06): expected totals come from test-side SQL / hand-checked
toy-lifecycle-v1 constants. Do NOT import compiler/executor to compute expected.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import pytest

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.agents.registry import ToolRegistry
from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.graph import build_analysis_graph, run_analysis
from aiyykf.analysis.state import (
    AnalysisState,
    cache_key,
    resolve_conditions,
)
from aiyykf.analysis.tools import register_analysis_tools
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import AccessDenied, Identity
from aiyykf.core.settings import Budget
from aiyykf.data.fixtures import build_fixture


# ---------------------------------------------------------------------------
# scripted gateway: replies may be ModelReply or (messages) -> ModelReply
# ---------------------------------------------------------------------------

class ScriptedGateway(ModelGateway):
    """Test double. Replies can inspect the message history (incl. tool
    observations) so tests can prove the loop is observation-driven."""

    def __init__(self, replies: list[Any]) -> None:
        super().__init__(api_key="scripted")
        self._replies = list(replies)
        self.calls = 0
        self.seen: list[list[dict[str, Any]]] = []

    @property
    def is_stub(self) -> bool:
        return False

    def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:
        self.calls += 1
        self.seen.append([dict(m) for m in messages])
        if not self._replies:
            raise AssertionError("ScriptedGateway ran out of replies")
        item = self._replies.pop(0)
        if callable(item):
            return item(messages)
        return item


def tool_call(name: str, args: dict[str, Any], call_id: str) -> ModelReply:
    return ModelReply(
        content=None,
        tool_calls=[
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ],
        model="scripted",
    )


def text_reply(content: str) -> ModelReply:
    return ModelReply(content=content, model="scripted")


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def catalog():
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    return load_catalog(path)


@pytest.fixture
def toy_db(tmp_path) -> Path:
    manifest = build_fixture("toy-lifecycle-v1", tmp_path)
    return manifest.database_path


def make_ctx(**budget_overrides) -> RequestContext:
    budget = Budget(**budget_overrides) if budget_overrides else Budget()
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-graph-1",
        budget=budget,
    )


FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}
# two windows whose M03 net goes 0 -> 20000 (growth)
WINDOW_EARLY = {"start": "2026-02-01", "end": "2026-02-05", "tz": "Asia/Shanghai"}
WINDOW_LATE = {"start": "2026-02-05", "end": "2026-02-09", "tz": "Asia/Shanghai"}


def build_registry(ctx, toy_db, catalog, **kwargs) -> ToolRegistry:
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
        **kwargs,
    )
    return registry


# ---------------------------------------------------------------------------
# real toy DB: M01/M02/M03 must come back correct through the agent loop
# ---------------------------------------------------------------------------

def test_real_toy_query_m01_m02_m03(toy_db, catalog) -> None:
    ctx = make_ctx()
    registry = build_registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call(
                "query_metrics",
                {"metric_ids": ["M01", "M02", "M03"], "period": FEB},
                "tc-1",
            ),
            text_reply("M01=30000, M02=10000, M03=20000 (cents)"),
        ]
    )
    result = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="2月净收情况？",
    )
    assert result["status"] == "completed"
    assert result["model_requests"] == 2
    assert result["result_refs"], "expected result_refs to record the query result"
    # hand-checked toy-lifecycle-v1 constants (cents)
    evidence = result["evidence"]
    assert evidence, "expected evidence rows from query_metrics"
    totals = evidence[-1]["totals"]
    assert totals["M01"] == 30000
    assert totals["M02"] == 10000
    assert totals["M03"] == 20000
    assert isinstance(totals["M01"], int)
    # observation actually reached the model
    tool_msgs = [m for m in result["messages"] if m.get("role") == "tool"]
    assert tool_msgs, "tool observation must be fed back into the model context"
    assert "M01" in tool_msgs[0]["content"]


# ---------------------------------------------------------------------------
# 观察增长时不得输出「下降已确认」
# ---------------------------------------------------------------------------

def test_observation_growth_must_not_claim_decline(toy_db, catalog) -> None:
    """Model insists on 「下降已确认」 while observations show growth (0 -> 20000).

    The graph is result-feedback-driven: it must refuse to publish the
    contradictory claim and fall back to an evidence-based statement.
    """
    ctx = make_ctx()
    registry = build_registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call(
                "query_metrics",
                {"metric_ids": ["M03"], "period": WINDOW_EARLY},
                "tc-1",
            ),
            tool_call(
                "query_metrics",
                {"metric_ids": ["M03"], "period": WINDOW_LATE},
                "tc-2",
            ),
            text_reply("下降已确认"),
            text_reply("下降已确认"),  # refuses to revise after feedback
            text_reply("下降已确认"),
        ]
    )
    result = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="净收是增长还是下降？",
    )
    content = result["content"] or ""
    assert "下降已确认" not in content, (
        f"observation shows growth but content claimed decline: {content!r}"
    )
    assert result["status"] == "completed"
    # both windows were really queried
    assert len(result["result_refs"]) == 2
    values = [e["totals"]["M03"] for e in result["evidence"]]
    assert values == [0, 20000]


def test_model_revises_after_result_feedback(toy_db, catalog) -> None:
    """Observation-driven branching: the model reads the observation and revises."""
    ctx = make_ctx()
    registry = build_registry(ctx, toy_db, catalog)

    def revise_on_growth(messages: list[dict[str, Any]]) -> ModelReply:
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        if len(tool_msgs) < 2:
            return text_reply("下降已确认")
        vals = []
        for m in tool_msgs:
            try:
                vals.append(json.loads(m["content"])["totals"]["M03"])
            except (json.JSONDecodeError, KeyError, TypeError):
                vals.append(None)
        if vals[-1] is not None and vals[-2] is not None and vals[-1] > vals[-2]:
            return text_reply("增长已确认")
        return text_reply("下降已确认")

    gateway = ScriptedGateway(
        [
            tool_call(
                "query_metrics",
                {"metric_ids": ["M03"], "period": WINDOW_EARLY},
                "tc-1",
            ),
            tool_call(
                "query_metrics",
                {"metric_ids": ["M03"], "period": WINDOW_LATE},
                "tc-2",
            ),
            text_reply("下降已确认"),  # wrong first guess
            revise_on_growth,          # reads observations, revises
        ]
    )
    result = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="净收是增长还是下降？",
    )
    content = result["content"] or ""
    assert "增长已确认" in content
    assert "下降已确认" not in content
    # the model really saw both tool observations before revising
    last_seen = gateway.seen[-1]
    tool_in_last = [m for m in last_seen if m.get("role") == "tool"]
    assert len(tool_in_last) >= 2


# ---------------------------------------------------------------------------
# bounded termination: unsupported scope / budget exhausted / bad args
# ---------------------------------------------------------------------------

def test_unknown_metric_terminates_bounded(toy_db, catalog) -> None:
    ctx = make_ctx()
    registry = build_registry(ctx, toy_db, catalog)
    # model keeps asking for an unsupported metric; must stop within budget
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-1"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-2"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-3"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-4"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-5"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-6"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-7"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-8"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-9"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-10"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-11"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-12"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-13"),
            tool_call("query_metrics", {"metric_ids": ["M99"], "period": FEB}, "tc-14"),
        ]
    )
    result = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="M99 是多少？",
    )
    assert result["status"] in {"budget_exceeded", "failed", "denied"}
    assert result["model_requests"] <= ctx.budget.max_model_requests_per_turn


def test_access_denied_terminates_bounded(toy_db, catalog) -> None:
    """Unsupported scope: identity without run_analysis must be denied, not looped."""
    ctx = RequestContext(
        identity=Identity(
            user_id="content_editor",
            capabilities=frozenset({"edit_documents"}),
            data_scopes=frozenset(),
        ),
        release_id="rel-1",
        trace_id="t-graph-denied",
        budget=Budget(),
    )
    registry = build_registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M01"], "period": FEB}, "tc-1"),
            tool_call("query_metrics", {"metric_ids": ["M01"], "period": FEB}, "tc-2"),
            text_reply("ok"),
        ]
    )
    result = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="M01 是多少？",
    )
    assert result["status"] == "denied"
    assert result["model_requests"] <= ctx.budget.max_model_requests_per_turn
    obs = result["observations"]
    assert obs and obs[0]["status"] in {"error", "rejected"}


def test_budget_exhausted_terminates(toy_db, catalog) -> None:
    ctx = make_ctx(max_model_requests_per_turn=2)
    registry = build_registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M01"], "period": FEB}, "tc-1"),
            tool_call("query_metrics", {"metric_ids": ["M01"], "period": FEB}, "tc-2"),
            tool_call("query_metrics", {"metric_ids": ["M01"], "period": FEB}, "tc-3"),
        ]
    )
    result = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="M01？",
    )
    assert result["status"] == "budget_exceeded"
    assert result["model_requests"] <= 2


def test_bad_args_terminate_bounded(toy_db, catalog) -> None:
    ctx = make_ctx()
    registry = build_registry(ctx, toy_db, catalog)
    # schema-level rejection: metric_ids must be an array
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-1"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-2"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-3"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-4"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-5"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-6"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-7"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-8"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-9"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-10"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-11"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-12"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-13"),
            tool_call("query_metrics", {"metric_ids": "M01", "period": FEB}, "tc-14"),
        ]
    )
    result = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="M01？",
    )
    assert result["status"] in {"budget_exceeded", "failed", "denied"}
    assert result["model_requests"] <= ctx.budget.max_model_requests_per_turn
    obs = result["observations"]
    assert obs and obs[0]["error_code"] in {"INVALID_ARGS", "TOOL_ERROR"}


def test_missing_time_rejected_by_tool(toy_db, catalog) -> None:
    """错参数: period/as_of is mandatory — TIME_REQUIRED surfaces as a tool error."""
    ctx = make_ctx()
    registry = build_registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M01"]}, "tc-1"),
            text_reply("请提供查询期间"),
        ]
    )
    result = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="M01？",
    )
    assert result["status"] == "completed"
    obs = result["observations"]
    assert obs and obs[0]["status"] == "error"
    assert "TIME" in (obs[0]["summary"] or "").upper() or "period" in (obs[0]["summary"] or "").lower()


# ---------------------------------------------------------------------------
# interface contract: AnalysisState fields, cache key, condition precedence
# ---------------------------------------------------------------------------

def test_analysis_state_carries_contract_fields() -> None:
    state = AnalysisState(question="q")
    for field in ("metric_ids", "period", "scope", "condition_revision", "result_refs"):
        assert hasattr(state, field), f"AnalysisState missing contract field: {field}"
    assert state.condition_revision == 1


def test_cache_key_binds_versions() -> None:
    base = dict(
        spec={"metric_ids": ["M01"], "period": FEB},
        scope=["CN-ALL"],
        catalog_version="v1",
        dataset_id="toy-lifecycle-v1",
        tool_version="query_metrics/1",
    )
    k1 = cache_key(**base)
    assert k1 == cache_key(**base)
    for change in (
        {"spec": {"metric_ids": ["M02"], "period": FEB}},
        {"scope": ["CN-EAST"]},
        {"catalog_version": "v2"},
        {"dataset_id": "other"},
        {"tool_version": "query_metrics/2"},
    ):
        assert cache_key(**{**base, **change}) != k1, f"key must change with {change}"


def test_user_conditions_override_defaults() -> None:
    defaults = {"metric_ids": ["M01"], "period": FEB, "scope": ["CN-ALL"]}
    user = {"metric_ids": ["M03"], "period": WINDOW_LATE}
    merged = resolve_conditions(user, defaults)
    assert merged["metric_ids"] == ["M03"]
    assert merged["period"] == WINDOW_LATE
    # untouched default survives
    assert merged["scope"] == ["CN-ALL"]
    # explicit None in user input must NOT clobber a default
    merged2 = resolve_conditions({"metric_ids": None}, defaults)
    assert merged2["metric_ids"] == ["M01"]


def test_tool_result_does_not_change_authorization(toy_db, catalog) -> None:
    """A successful query must not widen the identity's capabilities."""
    ctx = make_ctx()
    registry = build_registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call(
                "query_metrics",
                {"metric_ids": ["M01"], "period": FEB},
                "tc-1",
            ),
            text_reply("done"),
        ]
    )
    run_analysis(gateway, registry, ctx=ctx, question="M01？")
    assert ctx.identity.capabilities == frozenset({"run_analysis"})
    with pytest.raises(AccessDenied):
        from aiyykf.core.identity import authorize

        authorize(ctx.identity, "manage_grants")


def test_list_metrics_tool_lists_catalog(toy_db, catalog) -> None:
    ctx = make_ctx()
    registry = build_registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("list_metrics", {"topic": "净收"}, "tc-1"),
            text_reply("M03 期间净收款"),
        ]
    )
    result = run_analysis(gateway, registry, ctx=ctx, question="净收有哪些指标？")
    assert result["status"] == "completed"
    obs = result["observations"][0]
    assert obs["status"] == "ok"
    assert "M03" in obs["summary"]


def test_history_injected_before_user_question(toy_db, catalog) -> None:
    """指代消解（T04 对话上下文）：AskIn.history 注入到 system 之后、
    user 问题之前，让模型能解析"那退款呢"这类指代。"""
    ctx = make_ctx()
    registry = build_registry(ctx, toy_db, catalog)
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M02"], "period": FEB}, "tc-1"),
            text_reply("2月成功退款金额为 0 元。"),
        ]
    )
    history = [
        {"role": "user", "content": "2月支付金额是多少？"},
        {"role": "assistant", "content": "2月支付成功金额为 30000 分。"},
    ]
    result = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="那退款呢？",
        history=history,
    )
    assert result["status"] in {"completed", "needs_clarification"}
    # gateway 收到的首轮消息：system → 历史 → user 问题
    first = gateway.seen[0]
    assert first[0]["role"] == "system"
    assert first[1]["role"] == "user" and "2月支付金额是多少？" in first[1]["content"]
    assert first[2]["role"] == "assistant" and "30000" in first[2]["content"]
    assert first[-1]["role"] == "user" and "那退款呢" in first[-1]["content"]
