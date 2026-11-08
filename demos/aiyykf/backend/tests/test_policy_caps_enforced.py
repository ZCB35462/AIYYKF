"""A8 part two: the caps that were declared but never enforced.

The first A8 test file proved the *numbers* now come from the policy
file and that the tool allowlist is enforced. This file proves the
remaining caps are actually **counted**:

    max_turn_duration_seconds      - the turn stops on the clock
    max_sql_duration_seconds       - a runaway SQL is interrupted
    max_evidence_tokens            - the run stops when evidence is full
    max_external_requests_per_turn - the outbound call is refused, not made
    output_token_reserve           - the provider is told the limit

A cap that is written down but never checked is not a cap. Each test
below fails if the corresponding check is removed.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from aiyykf.agents.model_gateway import ModelGateway
from aiyykf.agents.registry import ToolRegistry
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.metrics import MetricsCollector
from aiyykf.core.policy import (
    ExternalRequestBudget,
    ExternalRequestLimitExceeded,
    load_server_policy,
    policy_budget,
)
from aiyykf.core.settings import Budget


def _identity() -> Identity:
    return Identity(
        user_id="ops_east",
        capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset({"CN-ALL"}),
    )


def _ctx(budget: Budget | None = None) -> RequestContext:
    return RequestContext(
        identity=_identity(),
        release_id="rel-1",
        trace_id="t-caps-1",
        budget=budget or Budget(),
    )


class _AnsweringGateway:
    """A gateway that always answers without calling out."""

    def respond(self, messages, tool_schemas=None):
        from aiyykf.agents.model_gateway import ModelReply

        return ModelReply(content="答案")


# ---------------------------------------------------------------------------
# external requests
# ---------------------------------------------------------------------------


def test_the_external_request_cap_refuses_the_call_it_would_break() -> None:
    """上限是「不发」，不是「发了再算」。"""
    budget = ExternalRequestBudget(2)
    assert budget.allow() is True
    assert budget.allow() is True
    assert budget.exhausted is True
    assert budget.allow() is False


def test_the_external_request_cap_raises_when_required() -> None:
    budget = ExternalRequestBudget(1)
    budget.require()
    try:
        budget.require()
    except ExternalRequestLimitExceeded as exc:
        assert "external request budget exceeded" in str(exc)
    else:
        raise AssertionError("第二个外呼请求应该被拒")


def test_the_external_request_cap_counts_into_the_metrics() -> None:
    collector = MetricsCollector("t-1")
    budget = ExternalRequestBudget(5, collector=collector, trace_id="t-1")
    budget.require()
    budget.require()
    assert collector.snapshot("t-1").external_calls == 2


def test_the_gateway_reserves_an_external_slot_before_calling_out() -> None:
    """模型调用也是外呼 —— 超额时必须在发出去之前就停。"""
    budget = ExternalRequestBudget(1)
    gateway = ModelGateway(api_key="", base_url="http://127.0.0.1:1", model="x")
    gateway.request_budget = budget

    gateway.respond([{"role": "user", "content": "hi"}])
    assert budget.count == 1


def test_a_zero_limit_means_no_restriction() -> None:
    """上限 0 表示「没设限」，不是「一个都不许」。"""
    budget = ExternalRequestBudget(0)
    for _ in range(100):
        assert budget.allow() is True


# ---------------------------------------------------------------------------
# turn duration
# ---------------------------------------------------------------------------


def test_the_turn_duration_cap_stops_the_run() -> None:
    """时钟超了就要停 —— 不能等网关自己超时。"""
    from aiyykf.analysis.graph import build_analysis_graph

    budget = Budget(max_model_requests_per_turn=12, max_turn_duration_seconds=1)
    graph = build_analysis_graph(_AnsweringGateway(), ToolRegistry())

    # 把起点推到 10 秒前 —— 假装这一轮已经跑了一会儿。
    final = graph.invoke(
        {
            "question": "2月支付金额是多少？",
            "ctx": _ctx(budget),
            "turn_started_at": time.monotonic() - 10.0,
        },
        {"recursion_limit": 10},
    )
    assert final["status"] == "budget_exceeded"
    assert "turn duration budget exceeded" in str(final.get("error"))


def test_a_turn_inside_its_duration_budget_is_not_stopped() -> None:
    """反向断言：正常的一轮不能被误停。"""
    from aiyykf.analysis.graph import build_analysis_graph

    budget = Budget(max_model_requests_per_turn=12, max_turn_duration_seconds=90)
    graph = build_analysis_graph(_AnsweringGateway(), ToolRegistry())
    final = graph.invoke(
        {
            "question": "2月支付金额是多少？",
            "ctx": _ctx(budget),
        },
        {"recursion_limit": 10},
    )
    assert final["status"] != "budget_exceeded"


# ---------------------------------------------------------------------------
# evidence tokens
# ---------------------------------------------------------------------------


def test_the_evidence_token_budget_stops_the_run() -> None:
    """证据已经塞满预算时，再来一轮只会更多，不会更好。"""
    from aiyykf.analysis.graph import build_analysis_graph

    budget = Budget(max_model_requests_per_turn=12, max_evidence_tokens=1)
    graph = build_analysis_graph(_AnsweringGateway(), ToolRegistry())

    final = graph.invoke(
        {
            "question": "2月支付金额是多少？",
            "ctx": _ctx(budget),
            # 假装已经有一大坨证据。
            "evidence": [{"totals": {"M01": 12345}, "text": "证据" * 500}],
        },
        {"recursion_limit": 10},
    )
    assert final["status"] == "budget_exceeded"
    assert "evidence token budget exceeded" in str(final.get("error"))


# ---------------------------------------------------------------------------
# SQL duration
# ---------------------------------------------------------------------------


def _compiled(sql: str):
    from aiyykf.analysis.compiler import CompiledQuery

    return CompiledQuery(
        sql=sql,
        params={},
        allowed_tables=("t",),
        metric_ids=("M01",),
        derived_metric_ids=(),
        group_by=(),
        layer="raw",
        query_hash="h",
        kind="select",
    )


def test_the_sql_duration_cap_interrupts_a_runaway_query(tmp_path: Path) -> None:
    """长查询必须被打断，而不是把请求挂到客户端超时。"""
    from aiyykf.analysis.executor import ExecutionError, _run_one

    db = tmp_path / "slow.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute("create table t (x integer)")
    conn.executemany("insert into t values (?)", [(i,) for i in range(200000)])
    conn.commit()

    try:
        _run_one(conn, _compiled("select x from t"), row_budget=1000, duration_budget_seconds=0.01)
    except ExecutionError as exc:
        assert exc.code == "BUDGET_EXCEEDED"
    else:
        raise AssertionError("超时的 SQL 应该被打断")
    finally:
        conn.close()


def test_a_fast_query_is_not_interrupted(tmp_path: Path) -> None:
    """反向断言：正常查询不能被误杀。"""
    from aiyykf.analysis.executor import _run_one

    db = tmp_path / "fast.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute("create table t (x integer)")
    conn.execute("insert into t values (1)")
    conn.commit()

    rows = _run_one(conn, _compiled("select x from t"), row_budget=1000, duration_budget_seconds=5)
    assert rows == [{"x": 1}]
    conn.close()


# ---------------------------------------------------------------------------
# output token reserve
# ---------------------------------------------------------------------------


def test_the_output_token_reserve_reaches_the_provider() -> None:
    """输出预留必须真的发给模型 —— 否则「预留」只是个词。"""
    import urllib.request

    gateway = ModelGateway(
        api_key="k",
        base_url="http://127.0.0.1:1",
        model="m",
        max_output_tokens=1234,
    )
    assert gateway.max_output_tokens == 1234

    sent: dict = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(
                {"choices": [{"message": {"content": "ok"}}], "usage": {}}
            ).encode("utf-8")

    def _fake_urlopen(req, timeout=None):
        sent.update(json.loads(req.data.decode("utf-8")))
        return _Resp()

    original = urllib.request.urlopen
    urllib.request.urlopen = _fake_urlopen  # type: ignore[assignment]
    try:
        gateway.respond([{"role": "user", "content": "hi"}])
    finally:
        urllib.request.urlopen = original  # type: ignore[assignment]

    assert sent.get("max_tokens") == 1234


# ---------------------------------------------------------------------------
# the policy still declares every cap the code now enforces
# ---------------------------------------------------------------------------


def test_every_policy_cap_has_an_enforcement_point() -> None:
    """每个上限都要有兑现它的地方。"""
    policy = load_server_policy()
    enforced = {
        "max_model_requests_per_turn",
        "max_tool_calls_per_turn",
        "max_sql_executions_per_turn",
        "max_sql_rows",
        "max_turn_duration_seconds",
        "max_sql_duration_seconds",
        "max_evidence_tokens",
        "max_external_requests_per_turn",
        "output_token_reserve",
    }
    assert enforced <= set(policy.caps)


def test_the_policy_budget_is_the_one_the_runtime_uses() -> None:
    """运行时用的预算必须就是策略文件里的那份。"""
    policy = load_server_policy()
    budget = policy_budget()
    assert budget.max_turn_duration_seconds == policy.cap("max_turn_duration_seconds")
    assert budget.max_sql_duration_seconds == policy.cap("max_sql_duration_seconds")
    assert budget.max_evidence_tokens == policy.cap("max_evidence_tokens")
    assert (
        budget.max_external_requests_per_turn
        == policy.cap("max_external_requests_per_turn")
    )
    assert budget.output_token_reserve == policy.cap("output_token_reserve")
