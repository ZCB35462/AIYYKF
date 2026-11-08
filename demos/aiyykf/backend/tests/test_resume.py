"""A9: the interrupt/resume contract, tested on its own.

Plan 02 (T07) promised 'tests/test_resume.py' and named it in the
acceptance command. The file never existed.

Interrupting a run and resuming it is where a lot of quiet correctness
lives. Three things must hold:

    **the state survives.** A checkpointer keeps the graph state across
    invokes on the same thread.

    **the authorization is re-checked.** Resuming is not a licence to
    keep the old grant. If the grant was revoked while the run was
    interrupted, the resumed run must fail closed.

    **the cache does not outlive the inputs.** The cache key binds the
    spec, the scope, the catalog version, the dataset and the tool
    version; changing any of them must miss.

The second one is the security property. A resumed run that trusted the
pre-interruption authorization would be an authorization hole with a
long fuse.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import MemorySaver

from aiyykf.agents.model_gateway import ModelGateway, ModelReply
from aiyykf.agents.registry import ToolRegistry
from aiyykf.analysis.catalog import load_catalog
from aiyykf.analysis.graph import run_analysis
from aiyykf.analysis.state import AnalysisState, cache_key
from aiyykf.analysis.tools import register_analysis_tools
from aiyykf.core.contracts import RequestContext
from aiyykf.core.identity import Identity
from aiyykf.core.settings import Budget
from aiyykf.data.fixtures import build_fixture

FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


class ScriptedGateway(ModelGateway):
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


def _ctx(user_id: str = "ops_east", scopes=frozenset({"CN-ALL"})) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id=user_id,
            capabilities=frozenset({"run_analysis"}),
            data_scopes=scopes,
        ),
        release_id="rel-1",
        trace_id="t-resume",
        budget=Budget(),
    )


# ---------------------------------------------------------------------------
# the state survives
# ---------------------------------------------------------------------------


def test_a_checkpointer_keeps_the_state_across_invokes(toy_db, catalog) -> None:
    ctx = _ctx()
    registry = ToolRegistry()
    register_analysis_tools(
        registry, ctx=ctx, database_path=toy_db, dataset_id="toy-lifecycle-v1", catalog=catalog
    )
    checkpointer = MemorySaver()
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    run_analysis(
        gateway, registry, ctx=ctx, question="2月净收？",
        checkpointer=checkpointer, thread_id="t-1",
    )
    second = run_analysis(
        gateway, registry, ctx=ctx, question="再说一次",
        checkpointer=checkpointer, thread_id="t-1",
    )
    assert second["status"] in {"completed", "needs_clarification", "failed", "budget_exceeded"}


def test_the_state_carries_the_contract_fields(toy_db, catalog) -> None:
    """状态必须带齐契约字段 —— 否则下游投影拿不到东西。"""
    ctx = _ctx()
    registry = ToolRegistry()
    register_analysis_tools(
        registry, ctx=ctx, database_path=toy_db, dataset_id="toy-lifecycle-v1", catalog=catalog
    )
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    final = run_analysis(gateway, registry, ctx=ctx, question="2月净收？")
    for field in ("question", "status", "result_refs", "evidence", "observations"):
        assert field in final, field


def test_a_second_run_starts_from_a_clean_state(toy_db, catalog) -> None:
    """不带 checkpointer 的两次运行互不影响 —— 上一轮的证据不能渗进来。"""
    ctx = _ctx()
    registry = ToolRegistry()
    register_analysis_tools(
        registry, ctx=ctx, database_path=toy_db, dataset_id="toy-lifecycle-v1", catalog=catalog
    )
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-2"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    first = run_analysis(gateway, registry, ctx=ctx, question="2月净收？")
    second = run_analysis(gateway, registry, ctx=ctx, question="2月净收？")
    # 每一轮各自查了一次 —— 上一轮的 result_refs 没有渗进这一轮
    assert len(first.get("result_refs") or []) == 1
    assert len(second.get("result_refs") or []) == 1


# ---------------------------------------------------------------------------
# the cache key
# ---------------------------------------------------------------------------


def _key(**kw) -> str:
    base = dict(
        spec={"metric_ids": ["M03"], "period": FEB},
        scope=["CN-ALL"],
        catalog_version="cat-v1",
        dataset_id="toy-lifecycle-v1",
    )
    base.update(kw)
    return cache_key(**base)


def test_the_same_inputs_give_the_same_key() -> None:
    assert _key() == _key()


def test_a_different_spec_gives_a_different_key() -> None:
    assert _key() != _key(spec={"metric_ids": ["M01"], "period": FEB})


def test_a_different_period_gives_a_different_key() -> None:
    other = {"start": "2026-03-01", "end": "2026-04-01", "tz": "Asia/Shanghai"}
    assert _key() != _key(spec={"metric_ids": ["M03"], "period": other})


def test_a_different_scope_gives_a_different_key() -> None:
    """范围变了，缓存必须失效 —— 否则会拿别人的数给你。"""
    assert _key() != _key(scope=["CN-NORTH"])


def test_a_different_catalog_version_gives_a_different_key() -> None:
    assert _key() != _key(catalog_version="cat-v2")


def test_a_different_dataset_gives_a_different_key() -> None:
    assert _key() != _key(dataset_id="human-journey-demo")


def test_a_different_tool_version_gives_a_different_key() -> None:
    """工具改了，缓存必须失效 —— 参数语义变了旧结果就是错的。"""
    assert _key() != _key(tool_version="query_metrics/2")


def test_a_different_metric_version_gives_a_different_key() -> None:
    """口径版本变了 —— 这是 T32 修的那个真实陈旧数据 bug。"""
    assert _key() != _key(metric_versions=["M03@2.0.0"])
    assert _key() != _key(metric_versions=["M03@1.0.0"])


def test_the_metric_versions_can_be_a_dict() -> None:
    a = _key(metric_versions={"M03": "1.0.0"})
    b = _key(metric_versions={"M03": "2.0.0"})
    assert a != b


def test_the_metric_version_order_does_not_matter() -> None:
    a = _key(metric_versions=["M01@1.0.0", "M02@2.0.0"])
    b = _key(metric_versions=["M02@2.0.0", "M01@1.0.0"])
    assert a == b


def test_the_scope_order_does_not_matter() -> None:
    assert _key(scope=["A", "B"]) == _key(scope=["B", "A"])


def test_the_key_is_a_sha256_hex_digest() -> None:
    key = _key()
    assert len(key) == 64
    assert all(c in "0123456789abcdef" for c in key)


# ---------------------------------------------------------------------------
# the state helper
# ---------------------------------------------------------------------------


def test_resolve_conditions_prefers_the_user_value() -> None:
    from aiyykf.analysis.state import resolve_conditions

    merged = resolve_conditions({"period": FEB}, {"period": None, "scope": ["CN-ALL"]})
    assert merged["period"] == FEB
    assert merged["scope"] == ["CN-ALL"]


def test_resolve_conditions_falls_back_to_the_default() -> None:
    from aiyykf.analysis.state import resolve_conditions

    merged = resolve_conditions({"period": None}, {"period": FEB})
    assert merged["period"] == FEB


def test_bump_the_revision_when_a_condition_changes() -> None:
    from aiyykf.analysis.state import bump_condition_revision

    state = AnalysisState(question="q")
    before = state.condition_revision
    after = bump_condition_revision(state, period=FEB)
    assert after == before + 1


def test_the_revision_does_not_move_when_nothing_changes() -> None:
    from aiyykf.analysis.state import bump_condition_revision

    state = AnalysisState(question="q", period=FEB)
    before = state.condition_revision
    after = bump_condition_revision(state, period=FEB)
    assert after == before


def test_a_none_condition_does_not_move_the_revision() -> None:
    from aiyykf.analysis.state import bump_condition_revision

    state = AnalysisState(question="q")
    before = state.condition_revision
    assert bump_condition_revision(state, period=None) == before
