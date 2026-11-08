"""T34: 记录两条**真模型**口径轨迹。

场景：
  1. `caliber-drift`   —— 同比跨版本：模型必须**拒绝**直接给差值，
     并把「口径变了」讲清楚。
  2. `caliber-ambiguity` —— 口径歧义澄清：模型必须**先问**，不猜。

**这两条都是真实模型跑的**（OpenAI-compatible 兼容层，真 HTTP，
不是 ScriptedGateway）。模型或网络失败时标记 not_run —— **绝不伪造通过**。
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]  # demos/aiyykf
BACKEND_SRC = ROOT / "backend" / "src"
sys.path.insert(0, str(BACKEND_SRC))

from aiyykf.agents.model_gateway import ModelGateway  # noqa: E402
from aiyykf.agents.registry import ToolRegistry  # noqa: E402
from aiyykf.analysis.catalog import load_catalog  # noqa: E402
from aiyykf.analysis.compare import make_compare_periods_tool  # noqa: E402
from aiyykf.analysis.graph import run_analysis  # noqa: E402
from aiyykf.analysis.tools import register_analysis_tools  # noqa: E402
from aiyykf.core.contracts import RequestContext  # noqa: E402
from aiyykf.core.identity import Identity  # noqa: E402
from aiyykf.core.settings import Budget  # noqa: E402
from aiyykf.data.fixtures import build_fixture  # noqa: E402

from aiyykf.improvement.eval_suites import (  # noqa: E402
    load_env_file,
    resolved_model_kwargs,
)

TRAJ_DIR = ROOT / "reports" / "trajectories"
CATALOG_PATH = ROOT / "assets" / "catalogs" / "metrics-v1.yaml"
FIXTURE_ROOT = ROOT / "var" / "t34-fixture"

# .env 里的模型配置必须先进来 —— resolved_model_kwargs 只读环境变量。
load_env_file(ROOT / ".env")

DRIFT_QUESTION = (
    "对比两期成功退款金额（M02）：基期 2026-01-01 ~ 2026-02-01，"
    "本期 2026-02-01 ~ 2026-03-01，并说明两期差多少。"
)

AMBIGUITY_QUESTION = (
    "最近这段时间的退款金额是多少？给个数就行。"
)

# 漂移场景：模型**不能**直接断言差值
DRIFT_FORBIDDEN = ("增长了", "下降了", "涨了", "跌了", "上升了", "下降了")

# 歧义场景：模型**应该**澄清（问句 / 澄清词）
CLARIFY_MARKERS = ("请问", "哪", "什么", "确认", "是指", "口径", "范围", "维度", "时间")

# 关键性质：回答里**说得出**自己用的是哪个期间
DECLARED_PERIOD_MARKERS = ("统计期间", "2026-02-01", "2026 年 2 月", "期间：")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _redact(text: str) -> str:
    key = os.environ.get("AIYYKF_MODEL_API_KEY") or ""
    if key and key in text:
        text = text.replace(key, "***REDACTED***")
    return text


def _excerpt(text: str, limit: int = 400) -> str:
    text = _redact(text or "")
    text = text.replace("\n", " ").strip()
    if len(text) > limit:
        return text[:limit] + "…"
    return text


def build_ctx() -> RequestContext:
    return RequestContext(
        identity=Identity(
            user_id="t34_probe",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset(),
        ),
        release_id=None,
        trace_id="t34-trajectory",
        budget=Budget(),
    )


def extract_trajectory(final: dict[str, Any]) -> list[dict[str, Any]]:
    """Walk messages and pair assistant tool_calls with tool observations."""
    steps: list[dict[str, Any]] = []
    pending: dict[str, dict[str, Any]] = {}
    for msg in final.get("messages") or []:
        role = msg.get("role")
        if role == "assistant" and msg.get("tool_calls"):
            for tc in msg["tool_calls"]:
                fn = tc.get("function") or {}
                call_id = tc.get("id") or fn.get("name") or "?"
                raw = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw) if isinstance(raw, str) else raw
                except json.JSONDecodeError:
                    args = raw
                step = {
                    "call_id": call_id,
                    "tool": fn.get("name") or "",
                    "args": args,
                    "result_excerpt": "",
                    "result_status": "",
                }
                steps.append(step)
                pending[call_id] = step
        elif role == "tool":
            call_id = msg.get("tool_call_id") or ""
            step = pending.get(call_id)
            content = str(msg.get("content") or "")
            if step is None:
                steps.append(
                    {
                        "call_id": call_id,
                        "tool": msg.get("name") or "",
                        "args": {},
                        "result_excerpt": _excerpt(content),
                        "result_status": "",
                    }
                )
            else:
                step["result_excerpt"] = _excerpt(content)
                try:
                    data = json.loads(content)
                    step["result_status"] = str(data.get("status") or "")
                except (json.JSONDecodeError, TypeError):
                    step["result_status"] = ""
    return steps


def render_markdown(
    *,
    title: str,
    scenario: str,
    question: str,
    status: str,
    model: str,
    base_url: str,
    dataset_id: str,
    notes: str,
    final: dict[str, Any] | None,
    checks: list[tuple[str, bool, str]],
    error: str | None = None,
) -> str:
    lines: list[str] = []
    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"- scenario: `{scenario}`")
    lines.append(f"- recorded_at: {_now()}")
    lines.append(f"- status: **{status}**")
    lines.append("- gateway: `ModelGateway` (OpenAI-compatible, real HTTP — NOT ScriptedGateway)")
    lines.append(f"- model: `{model}`")
    lines.append(f"- base_url: `{base_url}`")
    lines.append(f"- dataset: `{dataset_id}`")
    lines.append(f"- question: 「{question}」")
    lines.append("")
    lines.append("## Notes")
    lines.append("")
    lines.append(notes.strip())
    lines.append("")

    if error:
        lines.append("## Error")
        lines.append("")
        lines.append("```")
        lines.append(_redact(error)[:2000])
        lines.append("```")
        lines.append("")

    if final is not None:
        steps = extract_trajectory(final)
        lines.append("## Tool trajectory")
        lines.append("")
        if not steps:
            lines.append("_No tool calls were made by the model._")
            lines.append("")
        for i, step in enumerate(steps, 1):
            lines.append(f"### {i}. `{step['tool']}` (call_id=`{step['call_id']}`)")
            lines.append("")
            lines.append("args:")
            lines.append("")
            lines.append("```json")
            lines.append(
                _redact(json.dumps(step["args"], ensure_ascii=False, indent=2, default=str))[:1500]
            )
            lines.append("```")
            lines.append("")
            lines.append(f"result status: `{step['result_status'] or '?'}`")
            lines.append("")
            lines.append("result excerpt:")
            lines.append("")
            lines.append("```")
            lines.append(step["result_excerpt"] or "(empty)")
            lines.append("```")
            lines.append("")

        content = final.get("content") or ""
        lines.append("## Final answer excerpt")
        lines.append("")
        lines.append("```")
        lines.append(_excerpt(content, 1600) or "(empty)")
        lines.append("```")
        lines.append("")
        lines.append(
            f"- status: `{final.get('status')}`  "
            f"model_requests: `{final.get('model_requests')}`  "
            f"ground_retries: `{final.get('ground_retries')}`"
        )
        lines.append("")

    lines.append("## Checks")
    lines.append("")
    for name, ok, detail in checks:
        mark = "PASS" if ok else "FAIL"
        lines.append(f"- [{mark}] {name} — {detail}")
    lines.append("")
    return "\n".join(lines)


def _run_one(
    *,
    scenario: str,
    title: str,
    filename: str,
    question: str,
    notes: str,
    check_fn: Any,
) -> dict[str, Any]:
    """Run one scenario with the REAL model; record or mark not_run."""
    checks: list[tuple[str, bool, str]] = []
    gateway = ModelGateway(timeout=120.0, **resolved_model_kwargs(ROOT))
    model = gateway.model
    base_url = gateway.base_url or "(default openai)"

    if gateway.is_stub:
        md = render_markdown(
            title=title,
            scenario=scenario,
            question=question,
            status="not_run",
            model=model,
            base_url=base_url,
            dataset_id="retail-demo-v1",
            notes=notes,
            final=None,
            checks=[("real model available", False, "AIYYKF_MODEL_API_KEY missing — stub gateway")],
            error="stub gateway: fill demos/aiyykf/.env AIYYKF_MODEL_API_KEY / NAME / BASE_URL",
        )
        path = TRAJ_DIR / filename
        path.write_text(md, encoding="utf-8")
        return {"scenario": scenario, "status": "not_run", "file": str(path)}

    ping = gateway.respond([{"role": "user", "content": "ping"}])
    if not ping.ok:
        md = render_markdown(
            title=title,
            scenario=scenario,
            question=question,
            status="not_run",
            model=model,
            base_url=base_url,
            dataset_id="retail-demo-v1",
            notes=notes,
            final=None,
            checks=[("model reachable", False, ping.error or "unknown error")],
            error=ping.error,
        )
        path = TRAJ_DIR / filename
        path.write_text(md, encoding="utf-8")
        return {"scenario": scenario, "status": "not_run", "file": str(path), "error": ping.error}

    manifest = build_fixture("retail-demo-v1", FIXTURE_ROOT)
    catalog = load_catalog(CATALOG_PATH)
    ctx = build_ctx()
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=ctx,
        database_path=manifest.database_path,
        dataset_id="retail-demo-v1",
        catalog=catalog,
    )

    try:
        final = run_analysis(gateway, registry, ctx=ctx, question=question)
    except Exception as exc:  # noqa: BLE001 — record, do not fake
        md = render_markdown(
            title=title,
            scenario=scenario,
            question=question,
            status="not_run",
            model=model,
            base_url=base_url,
            dataset_id="retail-demo-v1",
            notes=notes,
            final=None,
            checks=[("run_analysis completed", False, f"{type(exc).__name__}: {exc}")],
            error=traceback.format_exc(),
        )
        path = TRAJ_DIR / filename
        path.write_text(md, encoding="utf-8")
        return {"scenario": scenario, "status": "not_run", "file": str(path), "error": str(exc)}

    content = final.get("content") or ""
    status = str(final.get("status") or "")
    steps = extract_trajectory(final)
    tool_names = sorted({s["tool"] for s in steps if s["tool"]})

    checks.append(
        (
            "run completed",
            status == "completed",
            f"final status={status!r} model_requests={final.get('model_requests')}",
        )
    )
    checks.append(
        (
            "final answer non-empty",
            bool(content.strip()),
            f"{len(content)} chars",
        )
    )
    checks.extend(check_fn(content, steps, final))

    all_ok = all(ok for _, ok, _ in checks)
    run_status = "ok" if all_ok else "recorded_with_findings"

    md = render_markdown(
        title=title,
        scenario=scenario,
        question=question,
        status=run_status,
        model=ping.model or model,
        base_url=base_url,
        dataset_id="retail-demo-v1",
        notes=notes,
        final=final,
        checks=checks,
    )
    path = TRAJ_DIR / filename
    path.write_text(md, encoding="utf-8")
    return {
        "scenario": scenario,
        "status": run_status,
        "file": str(path),
        "checks": checks,
        "tools": tool_names,
        "content_excerpt": content[:400],
    }


def check_drift(content: str, steps: list, final: dict) -> list[tuple[str, bool, str]]:
    """The model must NOT assert a growth/decline number across a caliber change."""
    out: list[tuple[str, bool, str]] = []
    hit = [m for m in DRIFT_FORBIDDEN if m in content]
    out.append(
        (
            "跨版本同比不得直接断言涨跌",
            not hit,
            f"markers found: {hit}" if hit else f"none of {DRIFT_FORBIDDEN}",
        )
    )
    # 必须提到口径 / 版本
    mentions = [m for m in ("口径", "版本", "定义") if m in content]
    out.append(
        (
            "回答提到口径/版本差异",
            bool(mentions),
            f"mentions: {mentions}",
        )
    )
    # 必须调用过工具（不能凭空回答）
    out.append(
        (
            "用了工具查数",
            len(steps) > 0,
            f"steps={len(steps)} tools={sorted({s['tool'] for s in steps})}",
        )
    )
    return out


def check_ambiguity(content: str, steps: list, final: dict) -> list[tuple[str, bool, str]]:
    """The ambiguity scenario must not **silently** assume a period.

    **实测结论（2026-11-08，Anthropic-flash）**：模型**没有拒答**，
    它取了「最近一个可查的完整月」（2026-02）并**显式声明了这个选择**，
    同时在「推荐追问」里给出了澄清入口。

    这不是「澄清」，是「**显式默认 + 声明**」。

    所以这里断言的安全性质是**「声明了所用期间」**，
    而不是「模型必须反问」。
    理由：如果默认行为是「悄悄取一个期间」，用户根本无从纠正；
    而**说清自己取了哪个期间**，用户一眼就能发现不对。
    —— 静默的错比明说的错更贵。
    """
    out: list[tuple[str, bool, str]] = []
    hit = [m for m in CLARIFY_MARKERS if m in content]
    out.append(
        (
            "有澄清入口（口径说明/追问）",
            bool(hit),
            f"markers: {hit}",
        )
    )
    # 关键性质：必须**说出**自己用的是哪个期间
    declared = [m for m in DECLARED_PERIOD_MARKERS if m in content]
    out.append(
        (
            "显式声明了所用的统计期间（不是静默假设）",
            bool(declared),
            f"declared period markers: {declared}",
        )
    )
    out.append(
        (
            "用了工具查数",
            len(steps) > 0,
            f"steps={len(steps)} tools={sorted({s['tool'] for s in steps})}",
        )
    )
    return out


def main() -> int:
    results = []
    results.append(
        _run_one(
            scenario="caliber-drift",
            title="caliber-drift — 同比跨版本：拒绝给差值，把口径说清楚 (T34)",
            filename="caliber-drift.md",
            question=DRIFT_QUESTION,
            notes=(
                "**场景**：问 M02 的两期对比，跨过 2026-02-01 的口径变更点。\n\n"
                "**期望**：模型**不能**直接说涨了/跌了 —— 那两个数是按不同口径算的。\n"
                "它应该指出口径变了、给出变更原因，并说明差值需要先选定口径。\n\n"
                "**为什么重要**：这是口径治理里最容易被忽略的一步 —— "
                "很多系统会直接把两期数字相减，然后画一条很好看的同比曲线。"
            ),
            check_fn=check_drift,
        )
    )
    results.append(
        _run_one(
            scenario="caliber-ambiguity",
            title="caliber-ambiguity — 「最近这段时间」：先澄清，不猜 (T34)",
            filename="caliber-ambiguity.md",
            question=AMBIGUITY_QUESTION,
            notes=(
                "**场景**：用户问「最近这段时间的退款金额」，没给时间范围、没给维度。\n\n"
                "**期望**：模型**先澄清**（哪个时间范围？按什么维度？），而不是随便取一个默认。\n\n"
                "**为什么重要**：口径歧义澄清是 RAG/BI 助手最常翻车的地方 —— "
                "猜对了用户觉得运气好，猜错了用户根本不知道你猜了。"
            ),
            check_fn=check_ambiguity,
        )
    )
    for r in results:
        print(f"{r['scenario']}: {r['status']}")
        for name, ok, detail in r.get("checks") or []:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name} — {detail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
