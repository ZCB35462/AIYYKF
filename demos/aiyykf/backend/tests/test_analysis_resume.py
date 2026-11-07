"""Optional T07: interrupt resume + revoked grants must not reuse old results.

Contract: cache key binds spec/scope/catalog/dataset/tool version; reading the
cache still re-authorizes. Tool results never widen authorization.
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
from aiyykf.core.identity import AccessDenied, Identity
from aiyykf.core.settings import Budget
from aiyykf.data.fixtures import build_fixture


class ScriptedGateway(ModelGateway):
    def __init__(self, replies: list[ModelReply]) -> None:
        super().__init__(api_key="scripted")
        self._replies = list(replies)

    @property
    def is_stub(self) -> bool:
        return False

    def respond(self, messages, tool_schemas=None, *, deadline=None) -> ModelReply:
        return self._replies.pop(0)


def tool_call(name: str, args: dict, call_id: str) -> ModelReply:
    import json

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


@pytest.fixture
def catalog():
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    return load_catalog(path)


@pytest.fixture
def toy_db(tmp_path) -> Path:
    return build_fixture("toy-lifecycle-v1", tmp_path).database_path


def make_ctx(capabilities=frozenset({"run_analysis"})) -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=capabilities,
            data_scopes=frozenset({"CN-ALL"}),
        ),
        release_id="rel-1",
        trace_id="t-resume",
        budget=Budget(),
    )


FEB = {"start": "2026-02-01", "end": "2026-03-01", "tz": "Asia/Shanghai"}


def test_checkpointer_resumes_same_thread(toy_db, catalog) -> None:
    """A compiled graph with a checkpointer keeps state across invokes."""
    ctx = make_ctx()
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )
    checkpointer = MemorySaver()
    gateway = ScriptedGateway(
        [
            tool_call("query_metrics", {"metric_ids": ["M03"], "period": FEB}, "tc-1"),
            ModelReply(content="净收 20000", model="scripted"),
        ]
    )
    first = run_analysis(
        gateway,
        registry,
        ctx=ctx,
        question="净收？",
        checkpointer=checkpointer,
        thread_id="thread-1",
    )
    assert first["status"] == "completed"
    assert first["result_refs"]

    # second turn on the same thread keeps prior result_refs in the checkpoint
    gateway2 = ScriptedGateway(
        [ModelReply(content="沿用上次结果", model="scripted")]
    )
    second = run_analysis(
        gateway2,
        registry,
        ctx=ctx,
        question="再看一次",
        checkpointer=checkpointer,
        thread_id="thread-1",
    )
    assert second["status"] == "completed"
    # prior evidence survives the resume (state is threaded, not rebuilt)
    assert len(second["result_refs"]) >= len(first["result_refs"])


def test_cache_read_still_reauthorizes_after_revocation(toy_db, catalog) -> None:
    """Same cache + revoked identity must deny — cache is not a permission grant."""
    cache: dict[str, str] = {}
    results: dict = {}

    privileged = make_ctx()
    reg1 = ToolRegistry()
    register_analysis_tools(
        reg1,
        ctx=privileged,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
        results=results,
        cache=cache,
    )
    fn1 = reg1._tools["query_metrics"].fn
    payload1 = fn1(metric_ids=["M01"], period=FEB)
    assert payload1["totals"]["M01"] == 30000
    assert payload1["cached"] is False
    assert cache, "expected the result to be cached"

    # a second registration with a revoked identity shares the same cache
    revoked = RequestContext(
        identity=Identity(
            user_id="ops_east",
            capabilities=frozenset(),  # run_analysis revoked
            data_scopes=frozenset({"CN-ALL"}),
            grant_revision=2,
        ),
        release_id="rel-1",
        trace_id="t-resume-revoked",
        budget=Budget(),
    )
    reg2 = ToolRegistry()
    register_analysis_tools(
        reg2,
        ctx=revoked,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
        results=results,
        cache=cache,
    )
    fn2 = reg2._tools["query_metrics"].fn
    with pytest.raises((AccessDenied, RuntimeError)):
        fn2(metric_ids=["M01"], period=FEB)


def test_cached_hit_reauthorizes_and_returns_cached_result(toy_db, catalog) -> None:
    """Cache hit serves the prior result but only after authorize() passes."""
    cache: dict[str, str] = {}
    results: dict = {}
    ctx = make_ctx()
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=ctx,
        database_path=toy_db,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
        results=results,
        cache=cache,
    )
    fn = registry._tools["query_metrics"].fn
    first = fn(metric_ids=["M01"], period=FEB)
    second = fn(metric_ids=["M01"], period=FEB)
    assert first["cached"] is False
    assert second["cached"] is True
    assert second["result_id"] == first["result_id"]
    assert second["totals"]["M01"] == 30000
