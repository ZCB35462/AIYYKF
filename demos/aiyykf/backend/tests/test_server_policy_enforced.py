"""A8: the server policy must be a control, not a comment.

What was broken
----------------
`assets/catalogs/server-policy.yaml` has existed since T13 and was read by
**zero** lines of code. The caps actually in force came from the
`Budget()` dataclass defaults, and the two sets of numbers disagreed:

    policy file : model 8  / tool 12 / turn 90s
    Budget()    : model 12 / tool 20 / turn 120s

A policy file nobody reads is worse than no policy file: it looks like a
control that exists. The fix is not to delete the file — it is to make the
file real, and to make the two impossible to drift apart.

What these tests pin
-------------------
1. The YAML is the source of truth for the caps.
2. The tool allowlist is enforced at the registry boundary.
3. The allowlist and the tools the code actually registers agree.
4. A missing policy file degrades to the library defaults, not to zero.
"""

from __future__ import annotations

from pathlib import Path

from aiyykf.agents.registry import ToolRegistry
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.policy import (
    ServerPolicy,
    load_server_policy,
    policy_budget,
    policy_path,
)
from aiyykf.core.settings import Budget


def _ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-policy-1",
        budget=Budget(),
    )


def test_the_policy_file_exists_and_declares_caps() -> None:
    policy = load_server_policy()
    assert policy.source, "策略文件没有被找到 —— 运行时读的是别的地方"
    assert policy.caps, "策略文件里没有任何 budget_caps"
    assert policy.allowed_tools, "策略文件里没有工具白名单"


def test_the_running_budget_comes_from_the_policy_file() -> None:
    """**真实预算必须等于策略文件声明的预算。**

    这是 A8 的核心断言：策略文件里的数字不是注释，是运行时上限。
    """
    policy = load_server_policy()
    budget = policy_budget()

    assert budget.max_model_requests_per_turn == policy.cap("max_model_requests_per_turn")
    assert budget.max_tool_calls_per_turn == policy.cap("max_tool_calls_per_turn")
    assert budget.max_sql_executions_per_turn == policy.cap("max_sql_executions_per_turn")
    assert budget.max_turn_duration_seconds == policy.cap("max_turn_duration_seconds")
    assert budget.max_sql_rows == policy.cap("max_sql_rows")


def test_the_policy_caps_are_the_tighter_ones() -> None:
    """策略值与旧的 dataclass 默认值不再一致 —— 这是有意的。

    计划 01 明确要求：模型 8 次、工具 12 次、总时长 90 秒。
    旧的 Budget() 默认值是 12/20/120，比计划松。
    """
    policy = load_server_policy()
    assert policy.cap("max_model_requests_per_turn") == 8
    assert policy.cap("max_tool_calls_per_turn") == 12
    assert policy.cap("max_turn_duration_seconds") == 90


def test_the_settings_budget_uses_the_policy() -> None:
    from aiyykf.core.settings import Settings

    settings = Settings(root=Path("unused"))
    assert settings.budget.max_model_requests_per_turn == 8
    assert settings.budget.max_tool_calls_per_turn == 12


def test_a_tool_outside_the_allowlist_is_refused() -> None:
    """**白名单不是声明，是拦截。**

    策略只允许 5 个工具；调别的必须被拒，且错误码是 TOOL_NOT_ALLOWED。
    """
    policy = load_server_policy()
    registry = ToolRegistry(policy=policy)

    registry.register(
        name="shell_exec",
        fn=lambda: {"ok": True},
        parameters={"type": "object", "properties": {}},
    )

    obs = registry.invoke("shell_exec", {}, _ctx(), "call-1")
    assert obs.status == "rejected"
    assert obs.error_code == "TOOL_NOT_ALLOWED"
    assert "server policy" in obs.summary


def test_an_allowed_tool_still_runs() -> None:
    policy = load_server_policy()
    registry = ToolRegistry(policy=policy)

    registry.register(
        name="list_metrics",
        fn=lambda: {"status": "ok", "count": 0},
        parameters={"type": "object", "properties": {}},
    )

    obs = registry.invoke("list_metrics", {}, _ctx(), "call-2")
    assert obs.status == "ok"
    assert obs.error_code is None


def test_the_allowlist_matches_the_tools_the_code_registers(tmp_path: Path) -> None:
    """**白名单必须和真正注册的工具一致。**

    这条测试是这次事故的直接教训：策略文件里写着 derive_facts ——
    一个从来不存在的工具；而真正存在的 compare_periods / get_records /
    find_metric_periods 它一个都没列。没人读的文件就会烂掉；
    被人读的文件就必须被维护。
    """
    from aiyykf.analysis.tools import register_analysis_tools

    registry = ToolRegistry(policy=load_server_policy())
    register_analysis_tools(
        registry,
        ctx=_ctx(),
        database_path=tmp_path / "x.sqlite",
        dataset_id="toy-lifecycle-v1",
    )
    registered = set(registry.names())
    allowed = set(load_server_policy().allowed_tools)

    assert allowed == registered, (
        f"策略白名单与实际注册的工具不一致：\n"
        f"  策略有但代码没有：{sorted(allowed - registered)}\n"
        f"  代码有但策略没有：{sorted(registered - allowed)}"
    )


def test_a_missing_policy_file_falls_back_to_the_defaults() -> None:
    """策略文件缺失时不能变成「上限全 0」（那会挡住所有查询）。"""
    missing = Path("definitely-not-here") / "server-policy.yaml"
    policy = load_server_policy(missing)
    assert policy.caps == {}
    assert policy.allows("anything") is True

    budget = Budget.from_policy(policy)
    assert budget.max_model_requests_per_turn == 12
    assert budget.max_tool_calls_per_turn == 20


def test_an_empty_allowlist_means_no_restriction_not_no_tools() -> None:
    """空白名单 = 没有记录限制，不是「什么都不许」。"""
    policy = ServerPolicy(allowed_tools=())
    assert policy.allows("query_metrics") is True


def test_a_partial_policy_keeps_the_library_default_for_unset_caps() -> None:
    """部分策略文件不能把没写的上限变成 0。"""
    policy = ServerPolicy(caps={"max_tool_calls_per_turn": 5})
    budget = Budget.from_policy(policy)
    assert budget.max_tool_calls_per_turn == 5
    assert budget.max_model_requests_per_turn == 12


def test_the_policy_file_has_no_cap_the_code_cannot_honour() -> None:
    """策略文件里的每个上限，代码都得认识。

    认识不了的上限等于谎言 —— 它看起来被限制了，其实没有。
    """
    from aiyykf.core.policy import _CAP_FIELDS

    import yaml

    raw = yaml.safe_load(policy_path().read_text(encoding="utf-8"))
    declared = set((raw.get("budget_caps") or {}).keys())
    assert declared <= set(_CAP_FIELDS), (
        f"策略文件声明了代码不认识的上限：{sorted(declared - set(_CAP_FIELDS))}"
    )


def test_an_allowed_but_unregistered_tool_is_unknown_not_not_allowed() -> None:
    """两层拒绝要分得清。

    白名单里的工具没注册 -> UNKNOWN_TOOL；不在白名单 -> TOOL_NOT_ALLOWED。
    两者混在一起就没法区分「策略没放行」和「实现漏了」。
    """
    policy = load_server_policy()
    registry = ToolRegistry(policy=policy)

    # query_metrics 在白名单里，但这个注册表没有注册它。
    obs = registry.invoke("query_metrics", {"metric_ids": ["M01"]}, _ctx(), "call-3")
    assert obs.status == "rejected"
    assert obs.error_code == "UNKNOWN_TOOL"


def test_the_registry_can_opt_out_of_the_allowlist_for_tests() -> None:
    """测试替身要显式退出白名单 —— 这个 opt-out 必须看得见。

    一个注册假工具名（echo/ok）的测试如果不显式退出白名单，就测不到
    它本来要测的东西了。把它做成必须写的参数，是为了让「这个测试
    不走策略」这件事出现在 diff 里。
    """
    registry = ToolRegistry(enforce_policy=False)
    registry.register(
        name="echo",
        fn=lambda: {"ok": True},
        parameters={"type": "object", "properties": {}},
    )
    obs = registry.invoke("echo", {}, _ctx(), "call-4")
    assert obs.status == "ok"
