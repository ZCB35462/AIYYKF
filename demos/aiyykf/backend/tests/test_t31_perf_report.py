"""T31 performance report: the renderer states only what the payload contains.

The renderer is the last step between measured numbers and a published
claim, so these tests pin the honesty properties: a missing number stays
missing, a failed run is not dropped, and the boundary section is always
present.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from perf_baseline import percentile, summarize  # noqa: E402
from perf_report import render_markdown  # noqa: E402


def _payload(**overrides) -> dict:
    base = {
        "generated_at": "2026-11-08T01:19:38+0800",
        "git_commit": "abc1234",
        "machine": {
            "platform": "Windows-11",
            "machine": "AMD64",
            "cpu_model": "i9-13900HX",
            "logical_cpus": 32,
            "total_memory_gb": 63.7,
            "python": "3.12.10",
            "python_implementation": "CPython",
        },
        "dataset": {
            "path": "business.sqlite",
            "sha256": "deadbeef",
            "manifest": {"seed": 42, "template_version": "retail-demo-v1"},
            "cash_events": 233,
            "inventory_events": 5,
        },
        "model": {
            "name": "Anthropic-flash",
            "base_url": "https://api.Anthropic.com",
            "provider": "openai-compatible",
            "stream": True,
        },
        "runs_requested": 2,
        "warmup_runs": 1,
        "records": [
            {
                "index": 1,
                "question": "2月的支付成功金额是多少？",
                "status": "completed",
                "total_ms": 4000.0,
                "model_ms": 3900.0,
                "model_ttfb_ms": 800.0,
                "sql_compile_ms": 0.5,
                "sql_exec_ms": 1.5,
                "tool_total_ms": 3.0,
                "model_calls": 3,
                "tool_calls": 1,
                "sql_compilations": 1,
                "sql_executions": 1,
                "prompt_tokens": 7700,
                "completion_tokens": 300,
                "total_tokens": 8000,
                "error": None,
                "answer_preview": "结论",
            },
            {
                "index": 2,
                "question": "1月的净收款是多少？",
                "status": "completed",
                "total_ms": 8000.0,
                "model_ms": 7950.0,
                "model_ttfb_ms": 1200.0,
                "sql_compile_ms": 0.4,
                "sql_exec_ms": 1.2,
                "tool_total_ms": 2.8,
                "model_calls": 2,
                "tool_calls": 1,
                "sql_compilations": 1,
                "sql_executions": 1,
                "prompt_tokens": 9000,
                "completion_tokens": 500,
                "total_tokens": 9500,
                "error": None,
                "answer_preview": "结论",
            },
        ],
    }
    base.update(overrides)
    return base


# --- percentile -------------------------------------------------------------


def test_percentile_of_empty_is_none() -> None:
    assert percentile([], 50) is None


def test_percentile_interpolates_like_numpy() -> None:
    # numpy.percentile([1,2,3,4], 50) == 2.5
    assert percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.5
    # numpy.percentile([1,2,3,4], 95) == 3.85
    assert abs(percentile([1.0, 2.0, 3.0, 4.0], 95) - 3.85) < 1e-9


def test_percentile_of_single_value() -> None:
    assert percentile([7.0], 95) == 7.0


def test_summarize_reports_n_and_percentiles() -> None:
    out = summarize([100.0, 200.0, 300.0])
    assert out["n"] == 3
    assert out["p50_ms"] == 200.0
    assert out["min_ms"] == 100.0
    assert out["max_ms"] == 300.0


def test_summarize_of_empty_reports_zero_samples() -> None:
    assert summarize([])["n"] == 0


# --- rendering --------------------------------------------------------------


def test_report_contains_the_required_sections() -> None:
    md = render_markdown(_payload())
    for heading in ("运行配置", "机器配置", "端到端延迟", "Token 成本", "召回率", "逐条记录", "诚实边界"):
        assert heading in md, heading


def test_report_states_the_machine_and_dataset_fingerprint() -> None:
    md = render_markdown(_payload())
    assert "i9-13900HX" in md
    assert "deadbeef" in md
    assert "retail-demo-v1" in md


def test_report_shows_p50_and_p95() -> None:
    md = render_markdown(_payload())
    assert "p50" in md
    assert "p95" in md


def test_report_never_claims_qps() -> None:
    """No load test was run, so the report must not state a throughput number."""
    md = render_markdown(_payload())
    assert "QPS" in md  # the boundary section names what is NOT claimed
    assert "无 QPS 宣称" in md


def test_report_does_not_invent_a_price() -> None:
    """Token counts are reported; money is not, because there is no price table."""
    md = render_markdown(_payload())
    assert "不给出金额" in md


def test_report_lists_every_run_including_failures() -> None:
    payload = _payload()
    payload["records"][1]["status"] = "failed"
    payload["records"][1]["error"] = "boom"
    md = render_markdown(payload)
    assert "failed" in md
    assert "boom" in md
    assert "未达 completed 状态" in md


def test_report_keeps_missing_token_counts_blank() -> None:
    payload = _payload()
    payload["records"][0]["prompt_tokens"] = None
    payload["records"][0]["completion_tokens"] = None
    payload["records"][0]["total_tokens"] = None
    md = render_markdown(payload)
    # the average must fall back to the em dash, not to 0
    assert "— " in md


def test_report_marks_non_stream_measurement_honestly() -> None:
    payload = _payload()
    payload["model"]["stream"] = False
    md = render_markdown(payload)
    assert "无独立首 token 边界" in md


def test_report_says_single_machine_single_process() -> None:
    md = render_markdown(_payload())
    assert "单机单进程" in md
    assert "演示级" in md
