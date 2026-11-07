#!/usr/bin/env python3
"""T31 performance baseline: measured end-to-end latency, tokens and SQL cost.

Runs N questions against a **fixed** dataset and writes the raw per-run
records plus a Markdown summary. Everything reported is measured in this
process — no estimate, no extrapolation, no carried-over number.

Usage (from demos/aiyykf):
    python scripts/perf_baseline.py --runs 20 --out reports/performance-baseline.md

Honesty rules enforced here:
- Every run is recorded; failures are recorded as failures, never dropped.
- Token counts come from the provider usage block; if the provider does not
  report usage, the field is null — never back-computed from text length.
- The dataset fingerprint (file sha256 + manifest meta) is recorded so a
  later run can prove it used the same data.
- The machine profile is recorded so a number is not portable by accident.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]  # demos/aiyykf
BACKEND_SRC = ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from aiyykf.analysis.catalog import load_catalog  # noqa: E402
from aiyykf.analysis.graph import run_analysis  # noqa: E402
from aiyykf.analysis.tools import register_analysis_tools  # noqa: E402
from aiyykf.agents.model_gateway import ModelGateway  # noqa: E402
from aiyykf.agents.registry import ToolRegistry  # noqa: E402
from aiyykf.core.contracts import RequestContext  # noqa: E402
from aiyykf.core.identity import Identity  # noqa: E402
from aiyykf.core.metrics import MetricsCollector  # noqa: E402
from aiyykf.core.settings import Budget  # noqa: E402


# --- questions under test ----------------------------------------------------

# Fixed, ordered, and business-meaningful. The same list is used for every
# run so p50/p95 compare like with like. These are the questions a 运营 or
# 门店主管 actually asks, not synthetic strings.
DEFAULT_QUESTIONS: tuple[str, ...] = (
    "2026年2月的支付成功金额是多少？",
    "2月期间净收款是多少？",
    "1月和2月的支付成功金额分别是多少？",
    "2月线上渠道的支付成功金额是多少？",
    "2月线下渠道的成功退款金额是多少？",
    "华东大区2月支付成功金额是多少？",
    "2月支付订单数和支付客户数分别是多少？",
    "2月支付订单客单价是多少？",
    "1月支付成功金额合计是多少？",
    "2月各渠道的支付成功金额分别是多少？",
    "华南大区2月的期间净收款是多少？",
    "2月成功的支付退款金额分别是多少？",
    "2026年2月线下门店的支付成功金额是多少？",
    "2月支付成功金额按大区拆分后是多少？",
    "1月期间净收款是多少？",
    "2月各地区的支付订单数分别是多少？",
    "2月成功退款金额是多少？",
    "1月支付订单客单价是多少？",
    "2月华东和华南的支付成功金额各是多少？",
    "2026年1月的支付成功金额和退款金额分别是多少？",
)


@dataclass
class RunRecord:
    """One measured question."""

    index: int
    question: str
    status: str
    total_ms: float
    model_ms: float = 0.0
    model_ttfb_ms: float | None = None
    sql_compile_ms: float = 0.0
    sql_exec_ms: float = 0.0
    tool_total_ms: float = 0.0
    model_calls: int = 0
    tool_calls: int = 0
    sql_compilations: int = 0
    sql_executions: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    error: str | None = None
    answer_preview: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "question": self.question,
            "status": self.status,
            "total_ms": round(self.total_ms, 3),
            "model_ms": round(self.model_ms, 3),
            "model_ttfb_ms": (
                round(self.model_ttfb_ms, 3) if self.model_ttfb_ms is not None else None
            ),
            "sql_compile_ms": round(self.sql_compile_ms, 3),
            "sql_exec_ms": round(self.sql_exec_ms, 3),
            "tool_total_ms": round(self.tool_total_ms, 3),
            "model_calls": self.model_calls,
            "tool_calls": self.tool_calls,
            "sql_compilations": self.sql_compilations,
            "sql_executions": self.sql_executions,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "error": self.error,
            "answer_preview": self.answer_preview,
        }


# --- environment fingerprint --------------------------------------------------


def machine_profile() -> dict[str, Any]:
    """Record enough to tell whether a number is portable."""
    cpu_model = ""
    try:
        if sys.platform.startswith("win"):
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            )
            value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            cpu_model = str(value).strip()
    except Exception:  # noqa: BLE001 — profile is best-effort metadata
        cpu_model = ""

    total_mem_gb = None
    if sys.platform.startswith("win"):
        # os.sysconf does not exist on Windows; read the physical memory from
        # the kernel instead of leaving the field blank.
        try:
            import ctypes

            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            total_mem_gb = round(status.ullTotalPhys / (1024**3), 1)
        except Exception:  # noqa: BLE001 — profile is best-effort metadata
            total_mem_gb = None
    else:
        try:
            total_mem_gb = round(
                os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (1024**3), 1
            )
        except (ValueError, OSError, AttributeError):
            total_mem_gb = None

    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_model": cpu_model,
        "logical_cpus": os.cpu_count(),
        "total_memory_gb": total_mem_gb,
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
    }


def git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return out.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def dataset_fingerprint(db_path: Path) -> dict[str, Any]:
    """Hash the dataset file and read its manifest meta.

    The manifest meta carries seed/template_version — the two facts that
    determine the content. The file hash pins the exact bytes.
    """
    import sqlite3

    info: dict[str, Any] = {"path": str(db_path.name)}
    if not db_path.is_file():
        info["ok"] = False
        info["error"] = "dataset file not found"
        return info
    digest = hashlib.sha256(db_path.read_bytes()).hexdigest()
    info["sha256"] = digest
    info["size_bytes"] = db_path.stat().st_size
    try:
        conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT value FROM dataset_manifest WHERE key='meta'"
            ).fetchone()
            info["manifest"] = json.loads(row[0]) if row else None
            info["cash_events"] = conn.execute(
                "SELECT COUNT(*) FROM cash_events"
            ).fetchone()[0]
            info["inventory_events"] = conn.execute(
                "SELECT COUNT(*) FROM inventory_events"
            ).fetchone()[0]
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        info["manifest_error"] = str(exc)[:200]
    info["ok"] = True
    return info


# --- statistics ---------------------------------------------------------------


def percentile(values: list[float], pct: float) -> float | None:
    """Linear-interpolation percentile (the numpy default)."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    k = (len(ordered) - 1) * (pct / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(ordered) - 1)
    frac = k - lo
    return float(ordered[lo] * (1 - frac) + ordered[hi] * frac)


def summarize(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "min_ms": round(min(values), 3),
        "p50_ms": round(percentile(values, 50) or 0.0, 3),
        "p95_ms": round(percentile(values, 95) or 0.0, 3),
        "max_ms": round(max(values), 3),
        "mean_ms": round(statistics.fmean(values), 3),
        "stdev_ms": round(statistics.stdev(values), 3) if len(values) > 1 else 0.0,
    }


# --- the run ------------------------------------------------------------------


def load_env_file(env_path: Path) -> None:
    if not env_path.is_file():
        return
    import re

    for line in env_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*([A-Z0-9_]+)=(.*)$", line)
        if m and m.group(1) not in os.environ:
            os.environ[m.group(1)] = m.group(2)


def run_once(
    *,
    index: int,
    question: str,
    gateway_kwargs: dict[str, Any],
    db_path: Path,
    dataset_id: str,
    catalog: Any,
    identity: Identity,
    stream: bool = False,
) -> RunRecord:
    """Run one question and record every measured stage.

    The gateway is built *after* the collector so both report into the same
    per-turn record — a shared gateway would attribute usage to the wrong turn.
    """
    trace_id = f"perf-{index:03d}"
    collector = MetricsCollector(trace_id)
    ctx = RequestContext(
        identity=identity,
        release_id=None,
        trace_id=trace_id,
        budget=Budget(),
        metrics=collector,
    )
    gateway = ModelGateway(
        metrics=collector,
        trace_id=trace_id,
        stream=stream,
        **gateway_kwargs,
    )
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=ctx,
        database_path=db_path,
        dataset_id=dataset_id,
        catalog=catalog,
    )
    started = time.perf_counter()
    status = "completed"
    error: str | None = None
    answer = ""
    try:
        final = run_analysis(gateway, registry, ctx=ctx, question=question)
        status = str(final.get("status") or final.get("state") or "completed")
        answer = str(final.get("display_text") or final.get("content") or "")
        if final.get("error"):
            error = str(final.get("error"))[:200]
    except Exception as exc:  # noqa: BLE001 — a failed run is data, not a crash
        status = "failed"
        error = f"{type(exc).__name__}: {exc}"[:200]
    total_ms = (time.perf_counter() - started) * 1000.0
    collector.record_total(total_ms)

    rec = collector.snapshot()
    stages = rec.stages_ms
    usage = rec.usage
    return RunRecord(
        index=index,
        question=question,
        status=status,
        total_ms=total_ms,
        model_ms=stages.get("model", 0.0),
        model_ttfb_ms=stages.get("model_ttfb"),
        sql_compile_ms=stages.get("sql_compile", 0.0),
        sql_exec_ms=stages.get("sql_exec", 0.0),
        tool_total_ms=stages.get("tool_total", 0.0),
        model_calls=rec.model_calls,
        tool_calls=rec.tool_calls,
        sql_compilations=rec.sql_compilations,
        sql_executions=rec.sql_executions,
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        total_tokens=usage.get("total_tokens"),
        error=error,
        answer_preview=answer.replace("\n", " ")[:120],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AIYYKF performance baseline (T31)")
    parser.add_argument("--runs", type=int, default=20, help="number of measured questions")
    parser.add_argument(
        "--dataset",
        default="retail-demo-v1",
        help="dataset id under var/ (default: retail-demo-v1)",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="explicit business.sqlite path (overrides --dataset)",
    )
    parser.add_argument(
        "--out",
        default="reports/performance-baseline.md",
        help="markdown report path relative to demos/aiyykf",
    )
    parser.add_argument(
        "--json-out",
        default="reports/eval/perf-baseline.json",
        help="raw JSON records path relative to demos/aiyykf",
    )
    parser.add_argument("--env-file", default=None, help="path to .env")
    parser.add_argument(
        "--stream",
        action="store_true",
        help="use streaming so a true first-token latency can be measured",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=1,
        help="warm-up runs executed before measurement (not counted)",
    )
    args = parser.parse_args(argv)

    load_env_file(Path(args.env_file) if args.env_file else ROOT / ".env")

    db_path = (
        Path(args.db) if args.db else ROOT / "var" / args.dataset / "business.sqlite"
    )
    if not db_path.is_file():
        print(f"ERROR: dataset not found: {db_path}", file=sys.stderr)
        return 2

    api_key = os.environ.get("AIYYKF_MODEL_API_KEY", "").strip()
    base_url = os.environ.get("AIYYKF_MODEL_BASE_URL", "").strip()
    model_name = os.environ.get("AIYYKF_MODEL_NAME", "").strip()
    if not api_key:
        print(
            "ERROR: no AIYYKF_MODEL_API_KEY — refusing to report a stub run as a "
            "performance baseline.",
            file=sys.stderr,
        )
        return 2

    catalog = load_catalog(ROOT / "assets" / "catalogs" / "metrics-v1.yaml")
    identity = Identity(
        user_id="perf-baseline",
        capabilities=frozenset({"run_analysis"}),
        data_scopes=frozenset({"CN-ALL"}),
        doc_scopes=frozenset({"*"}),
    )

    gateway_kwargs = {
        "api_key": api_key,
        "base_url": base_url,
        "model": model_name,
    }

    questions = list(DEFAULT_QUESTIONS)
    if args.runs <= len(questions):
        selected = questions[: args.runs]
    else:
        # Cycle the fixed list so a longer run still uses known questions.
        selected = [questions[i % len(questions)] for i in range(args.runs)]

    print(f"[perf] dataset={db_path}")
    print(f"[perf] model={model_name} stream={args.stream}")
    print(f"[perf] runs={len(selected)} warmup={args.warmup}")

    # Warm-up: fill caches / let the provider settle. Not counted.
    for i in range(max(0, args.warmup)):
        run_once(
            index=-1 - i,
            question=questions[0],
            gateway_kwargs=gateway_kwargs,
            db_path=db_path,
            dataset_id=args.dataset,
            catalog=catalog,
            identity=identity,
            stream=args.stream,
        )
        print(f"[perf] warmup {i + 1}/{args.warmup} done")

    records: list[RunRecord] = []
    for i, question in enumerate(selected, start=1):
        rec = run_once(
            index=i,
            question=question,
            gateway_kwargs=gateway_kwargs,
            db_path=db_path,
            dataset_id=args.dataset,
            catalog=catalog,
            identity=identity,
            stream=args.stream,
        )
        records.append(rec)
        print(
            f"[perf] {i}/{len(selected)} {rec.status} total={rec.total_ms:.0f}ms "
            f"model={rec.model_ms:.0f}ms sql={rec.sql_exec_ms:.0f}ms "
            f"tok={rec.total_tokens}"
        )

    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "machine": machine_profile(),
        "git_commit": git_commit(),
        "dataset": dataset_fingerprint(db_path),
        "model": {
            "name": model_name,
            "base_url": base_url,
            "provider": "openai-compatible",
            "stream": args.stream,
        },
        "runs_requested": args.runs,
        "warmup_runs": max(0, args.warmup),
        "records": [r.as_dict() for r in records],
    }
    json_out = ROOT / args.json_out
    json_out.parent.mkdir(parents=True, exist_ok=True)
    # Keep the previous run so the report can show a *measured* re-run delta
    # instead of an asserted stability claim.
    if json_out.is_file():
        prev_out = json_out.with_name(json_out.stem + "-previous" + json_out.suffix)
        prev_out.write_text(json_out.read_text(encoding="utf-8"), encoding="utf-8")
        payload["previous_run_file"] = prev_out.name
    json_out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"[perf] raw records: {json_out}")

    from perf_report import render_markdown  # local module, same dir

    out_path = ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        render_markdown(payload), encoding="utf-8"
    )
    print(f"[perf] report: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
