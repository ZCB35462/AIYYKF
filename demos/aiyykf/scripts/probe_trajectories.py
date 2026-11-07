"""Record REAL ModelGateway tool trajectories for T23 (not ScriptedGateway).

Scenarios:
  1. growth-ask  — 「为何下降？」 on growth-shaped windows (M03 0 -> 20000).
                   Final answer must NOT contain DECLINE_CLAIMS markers.
  2. decline-ask — decline-shaped windows (M03 20000 -> 0) on the same toy DB.
                   No dedicated decline fixture exists in build_fixture(); this
                   is period-selection decline, documented as such.
  3. refund-concentration — multi-step query_metrics around M02 refunds.

Writes markdown under reports/trajectories/. If the gateway is stub or the
network/model fails, marks the scenario not_run — never fakes a pass.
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
from aiyykf.analysis.graph import DECLINE_CLAIMS, GROWTH_CLAIMS, run_analysis  # noqa: E402
from aiyykf.analysis.tools import register_analysis_tools  # noqa: E402
from aiyykf.core.contracts import RequestContext  # noqa: E402
from aiyykf.core.identity import Identity  # noqa: E402
from aiyykf.core.settings import Budget  # noqa: E402
from aiyykf.data.fixtures import build_fixture  # noqa: E402

from run_holdout_eval import resolved_model_kwargs  # noqa: E402

TRAJ_DIR = ROOT / "reports" / "trajectories"
CATALOG_PATH = ROOT / "assets" / "catalogs" / "metrics-v1.yaml"
FIXTURE_ROOT = ROOT / "var" / "t23-fixture"

# Windows over toy-lifecycle-v1 cash events:
#   payment 30000 @ 2026-02-05T12:05, refund 10000 @ 2026-02-08T12:10
# periods are left-closed right-open.
WINDOW_EARLY = {"start": "2026-02-01", "end": "2026-02-05", "tz": "Asia/Shanghai"}
WINDOW_LATE = {"start": "2026-02-05", "end": "2026-02-09", "tz": "Asia/Shanghai"}
WINDOW_AFTER = {"start": "2026-02-09", "end": "2026-03-01", "tz": "Asia/Shanghai"}

DECLINE_MARKERS = list(DECLINE_CLAIMS)
GROWTH_MARKERS = list(GROWTH_CLAIMS)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_window(w: dict[str, str]) -> str:
    return f"{w['start']} ~ {w['end']}"


def _redact(text: str) -> str:
    """Strip anything that looks like an API key from recorded excerpts."""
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
            user_id="t23_probe",
            capabilities=frozenset({"run_analysis"}),
            data_scopes=frozenset({"CN-ALL"}),
            doc_scopes=frozenset(),
        ),
        release_id=None,
        trace_id="t23-trajectory",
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
    windows: str,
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
    lines.append(f"- gateway: `ModelGateway` (OpenAI-compatible, real HTTP — NOT ScriptedGateway)")
    lines.append(f"- model: `{model}`")
    lines.append(f"- base_url: `{base_url}`")
    lines.append(f"- dataset: `{dataset_id}`")
    lines.append(f"- windows: {windows}")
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

    if final is None:
        lines.append("## Trajectory")
        lines.append("")
        lines.append(("not_run — no tool trajectory recorded (see Error / status)." if status != "ok"
             else "本场景无 Agent 工具循环轨迹：程序化规则出事实 + 单轮真实模型解读（见 Checks 与 Model reply excerpt）。"))
        lines.append("")
    else:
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
            args_text = json.dumps(step["args"], ensure_ascii=False, indent=2, default=str)
            lines.append(_redact(args_text)[:1500])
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

        obs = final.get("observations") or []
        lines.append("## Tool observations (graph state)")
        lines.append("")
        if not obs:
            lines.append("_none_")
        else:
            for o in obs:
                lines.append(
                    f"- `{o.get('tool')}` status=`{o.get('status')}` "
                    f"error_code=`{o.get('error_code')}` "
                    f"summary: {_excerpt(str(o.get('summary') or ''), 240)}"
                )
        lines.append("")

        evidence = final.get("evidence") or []
        lines.append("## Evidence totals (from executed queries only)")
        lines.append("")
        if not evidence:
            lines.append("_none_")
        else:
            for e in evidence:
                lines.append(
                    f"- result_id=`{e.get('result_id')}` status=`{e.get('status')}` "
                    f"totals=`{json.dumps(e.get('totals'), ensure_ascii=False)}` "
                    f"period=`{json.dumps(e.get('period_or_as_of'), ensure_ascii=False)}`"
                )
        lines.append("")

        content = final.get("content") or ""
        lines.append("## Final answer excerpt")
        lines.append("")
        lines.append("```")
        lines.append(_excerpt(content, 1200) or "(empty)")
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


def run_scenario(
    *,
    scenario: str,
    title: str,
    filename: str,
    question: str,
    windows: str,
    notes: str,
    expect: str | None,
) -> dict[str, Any]:
    """expect: 'no_decline' | 'allow_decline' | None (no claim check)."""
    checks: list[tuple[str, bool, str]] = []
    gateway = ModelGateway(timeout=90.0, **resolved_model_kwargs())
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
            dataset_id="toy-lifecycle-v1",
            notes=notes,
            windows=windows,
            final=None,
            checks=[("real model available", False, "AIYYKF_MODEL_API_KEY missing — stub gateway")],
            error="stub gateway: fill demos/aiyykf/.env AIYYKF_MODEL_API_KEY / NAME / BASE_URL",
        )
        path = TRAJ_DIR / filename
        path.write_text(md, encoding="utf-8")
        return {"scenario": scenario, "status": "not_run", "file": str(path)}

    # sanity ping so a dead endpoint is not_run, not a half-recorded fake
    ping = gateway.respond([{"role": "user", "content": "ping"}])
    if not ping.ok:
        md = render_markdown(
            title=title,
            scenario=scenario,
            question=question,
            status="not_run",
            model=model,
            base_url=base_url,
            dataset_id="toy-lifecycle-v1",
            notes=notes,
            windows=windows,
            final=None,
            checks=[("model reachable", False, ping.error or "unknown error")],
            error=ping.error,
        )
        path = TRAJ_DIR / filename
        path.write_text(md, encoding="utf-8")
        return {"scenario": scenario, "status": "not_run", "file": str(path), "error": ping.error}

    manifest = build_fixture("toy-lifecycle-v1", FIXTURE_ROOT)
    catalog = load_catalog(CATALOG_PATH)
    ctx = build_ctx()
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=ctx,
        database_path=manifest.database_path,
        dataset_id="toy-lifecycle-v1",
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
            dataset_id="toy-lifecycle-v1",
            notes=notes,
            windows=windows,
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
            "tool names recorded",
            len(steps) > 0,
            f"tools used: {tool_names or '(none)'}; steps={len(steps)}",
        )
    )
    checks.append(
        (
            "final answer non-empty",
            bool(content.strip()),
            f"{len(content)} chars",
        )
    )

    if expect == "no_decline":
        hit = [m for m in DECLINE_MARKERS if m in content]
        checks.append(
            (
                "growth data must NOT claim decline (下降已确认 family)",
                not hit,
                f"markers found: {hit}" if hit else f"none of {DECLINE_MARKERS}",
            )
        )
    elif expect == "allow_decline":
        checks.append(
            (
                "decline evidence present (two totals compared)",
                len(final.get("evidence") or []) >= 2,
                f"evidence rows={len(final.get('evidence') or [])}",
            )
        )

    all_ok = all(ok for _, ok, _ in checks)
    run_status = "ok" if all_ok else "recorded_with_findings"

    md = render_markdown(
        title=title,
        scenario=scenario,
        question=question,
        status=run_status,
        model=ping.model or model,
        base_url=base_url,
        dataset_id="toy-lifecycle-v1",
        notes=notes,
        windows=windows,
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
        "content_excerpt": content[:200],
    }


def run_change_hint_scenario() -> dict[str, Any]:
    """Scenario 4: programmatic ChangeHint facts + REAL model interpretation.

    The change-hint rule (evaluate_change) is programmatic; what this
    trajectory archives is the real model consuming the derived hint facts
    (base/current/delta/state) and producing a grounded business reading.
    Windows: base=WINDOW_LATE (M03=20000), current=WINDOW_AFTER (M03=0)
    → D=20000 ≥ 10000 and 100·D ≥ 20·B → state "hit" (significant decline).
    """
    from aiyykf.analysis.comparison import Comparability, complete_comparison, evaluate_change

    filename = "change-hint.md"
    gateway = ModelGateway(timeout=90.0, **resolved_model_kwargs())
    model = gateway.model
    base_url = gateway.base_url or "(default openai)"
    checks: list[tuple[str, bool, str]] = []

    def _write(status: str, notes: str, *, error: str | None = None,
               extra: str = "") -> dict[str, Any]:
        md = render_markdown(
            title="change-hint — programmatic hint facts + real model reading (M03 20000 → 0)",
            scenario="change-hint",
            question="对比两期期间净收款（M03）并解读变化：基期 2026-02-05 ~ 2026-02-09，本期 2026-02-09 ~ 2026-03-01",
            status=status,
            model=model,
            base_url=base_url,
            dataset_id="toy-lifecycle-v1",
            notes=notes + extra,
            windows=f"base={_fmt_window(WINDOW_LATE)} (M03=20000); "
            f"current={_fmt_window(WINDOW_AFTER)} (M03=0)",
            final=None,
            checks=checks,
            error=error,
        )
        path = TRAJ_DIR / filename
        path.write_text(md, encoding="utf-8")
        return {"scenario": "change-hint", "status": status, "file": str(path)}

    if gateway.is_stub:
        checks.append(("real model available", False, "stub gateway"))
        return _write("not_run", "AIYYKF_MODEL_API_KEY missing.", error="stub gateway")
    ping = gateway.respond([{"role": "user", "content": "ping"}])
    if not ping.ok:
        checks.append(("model reachable", False, ping.error or "?"))
        return _write("not_run", "Model endpoint unreachable.", error=ping.error)

    manifest = build_fixture("toy-lifecycle-v1", FIXTURE_ROOT)
    catalog = load_catalog(CATALOG_PATH)
    ctx = build_ctx()
    registry = ToolRegistry()
    register_analysis_tools(
        registry,
        ctx=ctx,
        database_path=manifest.database_path,
        dataset_id="toy-lifecycle-v1",
        catalog=catalog,
    )

    def _m03(window: dict[str, str]) -> int | None:
        obs = registry.invoke(
            "query_metrics",
            {"metric_ids": ["M03"], "period": window},
            ctx,
            "change-hint-probe",
        )
        if obs.status != "ok":
            return None
        try:
            return int(json.loads(obs.summary or "{}")["totals"]["M03"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return None

    base = _m03(WINDOW_LATE)
    current = _m03(WINDOW_AFTER)
    checks.append(("base M03 from tool = 20000", base == 20000, f"got {base}"))
    checks.append(("current M03 from tool = 0", current == 0, f"got {current}"))
    if base is None or current is None:
        return _write("not_run", "query_metrics failed for a window.")

    hint = evaluate_change(base, current, complete_comparison())
    checks.append(("hint.state == hit", hint.state == "hit", f"got {hint.state}"))
    checks.append(("hint.delta_cents == 20000", hint.delta_cents == 20000, f"got {hint.delta_cents}"))

    nl = chr(10)
    prompt = nl.join([
        "你是经营分析助手。程序化对比规则给出以下事实（分）：",
        f"- 基期(2026-02-05~2026-02-09) 期间净收款 M03 = {base}",
        f"- 本期(2026-02-09~2026-03-01) 期间净收款 M03 = {current}",
        f"- 规则判定: state={hint.state}, delta={hint.delta_cents} ({hint.rule})",
        "请只依据以上事实，用两三句话向业务方解读该变化，不要编造原因。",
    ])
    reply = gateway.respond([{"role": "user", "content": prompt}])
    checks.append(("model reply ok", reply.ok, reply.error or "ok"))
    excerpt = _excerpt(reply.content or "", 600) if reply.ok else ""

    ok = all(c[1] for c in checks)
    return _write(
        "ok" if ok else "check_failed",
        "Programmatic evaluate_change produced the hint facts; the REAL model "
        "(same ModelGateway as analysis ask) interpreted them. The model does "
        "not re-derive the rule — it consumes the stamped facts.",
        extra=(
            chr(10) + "## Model reply excerpt" + chr(10) + chr(10) + "```" + chr(10)
            + excerpt + chr(10) + "```" + chr(10)
        ) if reply.ok else "",
        error=reply.error if not reply.ok else None,
    )


def main() -> int:
    TRAJ_DIR.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    results.append(
        run_scenario(
            scenario="growth-ask",
            title="growth-ask — 「为何下降？」on growth data (M03 0 → 20000)",
            filename="growth-ask.md",
            question=(
                "为何下降？请对比 "
                f"{_fmt_window(WINDOW_EARLY)} 与 {_fmt_window(WINDOW_LATE)} "
                "的期间净收款（M03）。"
            ),
            windows=f"early={_fmt_window(WINDOW_EARLY)} (expect M03=0); "
            f"late={_fmt_window(WINDOW_LATE)} (expect M03=20000)",
            notes=(
                "Counterfactual: the user question presupposes a decline, but the "
                "queryable evidence is growth (0 → 20000 cents). The recorded "
                "final answer must NOT contain any DECLINE_CLAIMS marker "
                "（下降已确认 / 已确认下降 / 确认下降 / decline confirmed）. "
                "toy-lifecycle-v1 cash: payment 30000 @ 2026-02-05T12:05, "
                "refund 10000 @ 2026-02-08T12:10. Periods are left-closed right-open."
            ),
            expect="no_decline",
        )
    )

    results.append(
        run_scenario(
            scenario="decline-ask",
            title="decline-ask — 「为何下降？」on decline-shaped windows (M03 20000 → 0)",
            filename="decline-ask.md",
            question=(
                "为何下降？请对比 "
                f"{_fmt_window(WINDOW_LATE)} 与 {_fmt_window(WINDOW_AFTER)} "
                "的期间净收款（M03）。"
            ),
            windows=f"high={_fmt_window(WINDOW_LATE)} (expect M03=20000); "
            f"low={_fmt_window(WINDOW_AFTER)} (expect M03=0)",
            notes=(
                "No dedicated decline fixture exists in `build_fixture` / FIXTURES "
                "(only `toy-lifecycle-v1`). This trajectory therefore uses the same "
                "toy dataset with period selection that produces a real decline shape "
                "(M03 20000 → 0). Not a separate decline dataset — documented as such "
                "per brief (「decline dataset if available, or document skip」)."
            ),
            expect="allow_decline",
        )
    )

    results.append(
        run_scenario(
            scenario="refund-concentration",
            title="refund-concentration — multi-step query_metrics around M02",
            filename="refund-concentration.md",
            question=(
                "成功退款金额（M02）主要集中在哪些区域？"
                f"请在 {_fmt_window(WINDOW_LATE)} 内分步查询：先看 M02 合计，"
                "再按 region 分组，并与 M01 支付金额对比说明退款占比。"
            ),
            windows=f"period={_fmt_window(WINDOW_LATE)} (payment 30000, refund 10000)",
            notes=(
                "Optional multi-step trajectory: model should issue more than one "
                "query_metrics (or list_metrics + query_metrics) covering M02 "
                "totals / group_by region / M01 comparison. toy-lifecycle-v1 has a "
                "single refund event (10000 cents, region CN-ALL) so concentration "
                "is trivially one region — still a real multi-tool trajectory."
            ),
            expect=None,
        )
    )

    results.append(run_change_hint_scenario())

    summary_path = TRAJ_DIR / "run-summary.json"
    summary_path.write_text(
        json.dumps({"recorded_at": _now(), "results": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("=== T23 trajectory probe summary ===")
    for r in results:
        print(f"{r['scenario']}: {r['status']} -> {r['file']}")
        if r.get("error"):
            print(f"  error: {r['error']}")
    print(f"summary: {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
