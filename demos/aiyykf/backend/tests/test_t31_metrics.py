"""T31 instrumentation: latency stages, token usage, audit rows.

Every assertion here is about *measurement plumbing* only. The numbers a
report claims come from the real run (scripts/perf_baseline.py), not from
these tests — the tests prove the plumbing records what it says it records.
"""

from __future__ import annotations

import json
from pathlib import Path

from aiyykf.agents.model_gateway import ModelGateway, _normalize_usage
from aiyykf.core.audit import AuditLog
from aiyykf.core.identity import AccountStore
from aiyykf.core.metrics import (
    JsonlMetricsSink,
    MetricsCollector,
    MetricsSink,
    TurnMetrics,
)


def _sse_lines(*payloads: str) -> list[bytes]:
    """Build a raw SSE byte stream (data: lines + [DONE]).

    Built from str then encoded, because bytes literals cannot hold non-ASCII
    content directly.
    """
    chunks = [f"data: {p}\n".encode("utf-8") for p in payloads]
    chunks.append(b"data: [DONE]\n")
    return chunks


# --- usage normalization -----------------------------------------------------


def test_normalize_usage_derives_total_when_provider_omits_it() -> None:
    out = _normalize_usage({"prompt_tokens": 10, "completion_tokens": 5})
    assert out["prompt_tokens"] == 10
    assert out["completion_tokens"] == 5
    assert out["total_tokens"] == 15


def test_normalize_usage_keeps_provider_total() -> None:
    out = _normalize_usage({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 99})
    assert out["total_tokens"] == 99


def test_normalize_usage_tolerates_malformed_values() -> None:
    """A malformed usage block must not raise — it comes off the network."""
    out = _normalize_usage({"prompt_tokens": "abc", "completion_tokens": None})
    assert out["prompt_tokens"] == 0
    assert out["completion_tokens"] == 0
    assert out["total_tokens"] == 0


def test_normalize_usage_of_empty_payload_is_all_zero() -> None:
    out = _normalize_usage(None)
    assert out == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


# --- collector ---------------------------------------------------------------


def test_collector_records_model_call_with_usage() -> None:
    c = MetricsCollector()
    c.record_model_call(duration_ms=120.5, usage={"prompt_tokens": 30, "completion_tokens": 40})
    rec = c.snapshot()
    assert rec.model_calls == 1
    assert rec.stages_ms["model"] == 120.5
    assert rec.usage["prompt_tokens"] == 30
    assert rec.usage["completion_tokens"] == 40


def test_collector_sums_repeated_model_calls() -> None:
    """One turn can call the model several times; the stage must sum."""
    c = MetricsCollector()
    c.record_model_call(duration_ms=100.0, usage={"prompt_tokens": 10})
    c.record_model_call(duration_ms=250.0, usage={"prompt_tokens": 20, "completion_tokens": 7})
    rec = c.snapshot()
    assert rec.model_calls == 2
    assert rec.stages_ms["model"] == 350.0
    assert rec.usage["prompt_tokens"] == 30
    assert rec.usage["completion_tokens"] == 7


def test_collector_keeps_first_ttfb_only() -> None:
    """TTFB is a property of the first token of the turn, not a sum."""
    c = MetricsCollector()
    c.record_model_call(duration_ms=100.0, ttfb_ms=40.0)
    c.record_model_call(duration_ms=200.0, ttfb_ms=150.0)
    rec = c.snapshot()
    assert rec.stages_ms["model_ttfb"] == 40.0
    assert rec.stages_ms["model"] == 300.0


def test_collector_separates_sql_compile_and_exec() -> None:
    c = MetricsCollector()
    c.record_sql_compile(duration_ms=3.5)
    c.record_sql_exec(duration_ms=12.0)
    rec = c.snapshot()
    assert rec.sql_compilations == 1
    assert rec.sql_executions == 1
    assert rec.stages_ms["sql_compile"] == 3.5
    assert rec.stages_ms["sql_exec"] == 12.0


def test_collector_total_is_set_not_summed() -> None:
    c = MetricsCollector()
    c.record_total(1000.0)
    c.record_total(50.0)
    assert c.snapshot().total_ms == 50.0


def test_collector_ignores_negative_durations() -> None:
    c = MetricsCollector()
    c.record_model_call(duration_ms=-5.0)
    assert c.snapshot().stages_ms.get("model", 0.0) == 0.0


def test_collector_isolates_traces() -> None:
    c = MetricsCollector()
    c.record_model_call(duration_ms=10.0, trace_id="a")
    c.record_model_call(duration_ms=90.0, trace_id="b")
    assert c.snapshot("a").stages_ms["model"] == 10.0
    assert c.snapshot("b").stages_ms["model"] == 90.0


def test_collector_as_dict_is_json_serializable() -> None:
    c = MetricsCollector()
    c.record_model_call(duration_ms=1.23456, usage={"prompt_tokens": 1})
    blob = json.dumps(c.as_dict(), ensure_ascii=False)
    assert "stages_ms" in blob
    assert "model" in blob


# --- gateway wiring ----------------------------------------------------------


def test_stub_gateway_records_latency_and_usage() -> None:
    c = MetricsCollector()
    gw = ModelGateway(api_key=None, model="stub", metrics=c, trace_id="t1")
    reply = gw.respond([{"role": "user", "content": "hi"}])
    assert reply.ok
    assert reply.latency_ms is not None and reply.latency_ms >= 0
    rec = c.snapshot("t1")
    assert rec.model_calls == 1
    assert rec.usage["prompt_tokens"] == 0


def test_real_gateway_records_usage_from_provider(monkeypatch) -> None:
    """The provider usage block must reach the collector, not be dropped."""
    captured = {}

    class FakeResp:
        status = 200

        def read(self):
            return (
                b'{"choices":[{"message":{"content":"hi"}}],'
                b'"usage":{"prompt_tokens":31,"completion_tokens":52,"total_tokens":83},'
                b'"model":"m"}'
            )

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        return FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    c = MetricsCollector()
    gw = ModelGateway(
        api_key="sk-test",
        base_url="https://api.Anthropic.com",
        model="Anthropic-chat",
        metrics=c,
        trace_id="t2",
    )
    reply = gw.respond([{"role": "user", "content": "你好"}])
    assert reply.ok
    assert reply.usage["prompt_tokens"] == 31
    assert reply.usage["completion_tokens"] == 52
    rec = c.snapshot("t2")
    assert rec.usage["prompt_tokens"] == 31
    assert rec.usage["total_tokens"] == 83
    assert rec.model_calls == 1
    assert rec.stages_ms["model"] > 0


def test_gateway_without_collector_still_works() -> None:
    """Instrumentation is optional — the product path must be unaffected."""
    gw = ModelGateway(api_key=None, model="stub")
    reply = gw.respond([{"role": "user", "content": "hi"}])
    assert reply.ok
    assert reply.latency_ms is not None


def test_gateway_survives_a_broken_collector(monkeypatch) -> None:
    """A collector that raises must never break the model call."""
    c = MetricsCollector()

    def boom(**kwargs):
        raise RuntimeError("collector exploded")

    monkeypatch.setattr(c, "record_model_call", boom)
    gw = ModelGateway(api_key=None, model="stub", metrics=c)
    reply = gw.respond([{"role": "user", "content": "hi"}])
    assert reply.ok


def test_gateway_streaming_reports_true_ttfb(monkeypatch) -> None:
    """Streaming is the only way to measure a real first-token boundary."""
    lines = _sse_lines(
        '{"model":"m","choices":[{"delta":{"content":"\u4f60"}}]}',
        '{"model":"m","choices":[{"delta":{"content":"\u597d"}}]}',
        '{"model":"m","usage":{"prompt_tokens":5,"completion_tokens":2}}',
    )

    class FakeResp:
        status = 200

        def __iter__(self):
            return iter(lines)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResp())
    c = MetricsCollector()
    gw = ModelGateway(
        api_key="sk-test",
        base_url="https://api.Anthropic.com",
        model="m",
        metrics=c,
        trace_id="t3",
        stream=True,
    )
    reply = gw.respond([{"role": "user", "content": "hi"}])
    assert reply.ok
    assert reply.content == "你好"
    assert reply.ttfb_ms is not None and reply.ttfb_ms >= 0
    assert reply.usage["prompt_tokens"] == 5
    rec = c.snapshot("t3")
    assert "model_ttfb" in rec.stages_ms


def test_gateway_streaming_assembles_tool_calls(monkeypatch) -> None:
    """Streamed tool-call deltas must reassemble into one function call."""
    import json as _json

    # The tool-call arguments arrive in two deltas and must be concatenated.
    part_a = _json.dumps(
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "query_metrics",
                                    "arguments": '{"metric',
                                },
                            }
                        ]
                    }
                }
            ]
        },
        ensure_ascii=False,
    )
    part_b = _json.dumps(
        {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "function": {"arguments": '_ids":["M01"]}'},
                            }
                        ]
                    }
                }
            ]
        },
        ensure_ascii=False,
    )
    lines = _sse_lines(part_a, part_b)

    class FakeResp:
        status = 200

        def __iter__(self):
            return iter(lines)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: FakeResp())
    gw = ModelGateway(
        api_key="sk-test", base_url="https://api.Anthropic.com", model="m", stream=True
    )
    reply = gw.respond([{"role": "user", "content": "hi"}])
    assert reply.ok
    assert len(reply.tool_calls) == 1
    call = reply.tool_calls[0]
    assert call["id"] == "call_1"
    assert call["function"]["name"] == "query_metrics"
    assert json.loads(call["function"]["arguments"]) == {"metric_ids": ["M01"]}


# --- audit -------------------------------------------------------------------


def test_audit_records_latency_and_usage() -> None:
    log = AuditLog()
    log.record(
        action="analysis.ask",
        user_id="ops_east",
        trace_id="t-1",
        outcome="completed",
        latency_ms=1234.5678,
        usage={"prompt_tokens": 100, "completion_tokens": 50},
    )
    entry = log.entries()[-1]
    assert entry["safe_details"]["latency_ms"] == 1234.568
    assert entry["safe_details"]["usage"] == {
        "prompt_tokens": 100,
        "completion_tokens": 50,
    }


def test_audit_omits_latency_when_not_supplied() -> None:
    log = AuditLog()
    log.record(
        action="auth.login",
        user_id="u",
        trace_id="t",
        outcome="success",
    )
    entry = log.entries()[-1]
    assert "latency_ms" not in entry["safe_details"]
    assert "usage" not in entry["safe_details"]


def test_audit_still_strips_forbidden_keys_alongside_latency() -> None:
    """T31 must not weaken the existing secret-stripping rule."""
    log = AuditLog()
    log.record(
        action="analysis.query",
        user_id="u",
        trace_id="t",
        outcome="completed",
        safe_details={"sql": "SELECT 1", "api_key": "sk-secret"},
        latency_ms=10.0,
    )
    entry = log.entries()[-1]
    assert "sql" not in entry["safe_details"]
    assert "api_key" not in entry["safe_details"]
    assert entry["safe_details"]["latency_ms"] == 10.0


# --- sinks -------------------------------------------------------------------


def test_metrics_sink_keeps_bounded_history() -> None:
    sink = MetricsSink(max_records=3)
    for i in range(5):
        sink.write({"i": i})
    records = sink.records()
    assert len(records) == 3
    assert records[-1]["i"] == 4


def test_metrics_sink_callback_failure_does_not_break_the_writer() -> None:
    sink = MetricsSink()
    sink.add_callback(lambda payload: (_ for _ in ()).throw(RuntimeError("boom")))
    sink.write({"i": 1})
    assert sink.records()[-1]["i"] == 1


def test_jsonl_sink_writes_one_line_per_record(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "metrics.jsonl"
    sink = JsonlMetricsSink(target)
    sink.write({"a": 1})
    sink.write({"a": 2})
    lines = target.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["a"] == 1


def test_jsonl_sink_swallows_write_failures(tmp_path: Path) -> None:
    """A file that cannot be written must not raise into the caller."""
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    sink = JsonlMetricsSink(blocker / "metrics.jsonl")
    sink.write({"a": 1})  # must not raise


# --- request context ---------------------------------------------------------


def test_request_context_carries_a_collector(tmp_path: Path) -> None:
    from aiyykf.core.contracts import RequestContext
    from aiyykf.core.identity import Identity

    store = AccountStore(db_path=tmp_path / "var" / "app_state.sqlite")
    store.seed_demo_accounts()
    ident = store._load_identity("ops_east")
    assert ident is not None
    collector = MetricsCollector()
    ctx = RequestContext(
        identity=ident,
        trace_id="t-9",
        metrics=collector,
    )
    assert ctx.metrics is collector
    # the collector must not leak into serialized payloads
    assert "metrics" not in ctx.model_dump()


def test_turn_metrics_as_dict_shape() -> None:
    rec = TurnMetrics(trace_id="t")
    rec.add_stage("model", 1.0)
    rec.merge_usage({"prompt_tokens": 2})
    payload = rec.as_dict()
    assert payload["trace_id"] == "t"
    assert payload["stages_ms"]["model"] == 1.0
    assert payload["usage"]["prompt_tokens"] == 2
