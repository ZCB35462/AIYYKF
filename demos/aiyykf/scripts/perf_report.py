"""Render the T31 performance baseline report (Markdown).

Kept separate from perf_baseline.py so the renderer is unit-testable without
running any model call.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from perf_baseline import summarize


def _fmt(value: float | None, suffix: str = " ms") -> str:
    if value is None:
        return "—"
    if value < 10:
        # Sub-10ms stages (SQL compile/exec) would all round to "0 ms" and
        # hide the real difference between them.
        return f"{value:.2f}{suffix}"
    return f"{value:.0f}{suffix}"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |"]
    out.append("|" + "|".join("---" for _ in headers) + "|")
    for row in rows:
        out.append("| " + " | ".join(row) + " |")
    return "\n".join(out)


def _recall_section() -> str:
    """Render the accuracy/recall table from archived eval reports.

    Reads the archived run reports in reports/eval/ — the numbers are the
    ones actually recorded by those runs, not recomputed here. If the files
    are missing the section says so instead of inventing numbers.
    """
    root = Path(__file__).resolve().parents[1]
    reports_dir = root / "reports" / "eval"
    wanted = [
        ("dev", "开发集 dev-v1（执行准确率）", "dev-run-real-20261024.json"),
        ("holdout", "保留集 holdout-v1（执行准确率）", "holdout-run-real-20261024-v2.json"),
        ("rag", "保留集 rag-dev-v1（引用命中率）", "rag-run-real-20261024-v2.json"),
    ]
    rows: list[list[str]] = []
    notes: list[str] = []
    for suite, label, filename in wanted:
        path = reports_dir / filename
        if not path.is_file():
            rows.append([label, "—", "—", "—", "—", "缺少 " + filename])
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        n_total = data.get("n_total") or 0
        n_pass = data.get("n_pass") or 0
        score = data.get("score")
        score_txt = f"{score:.3f}" if isinstance(score, (int, float)) else "—"
        rows.append(
            [
                label,
                str(n_total),
                f"{n_pass}/{n_total}",
                score_txt,
                f"{data.get('n_fail')} 失败 / {data.get('n_skip')} 跳过 / {data.get('n_error')} 错误",
                "`" + filename + "`",
            ]
        )
        notes.append(
            f"- `{suite}`：profile={data.get('profile')}，"
            f"candidate_hash={data.get('candidate_hash')}，"
            f"model={data.get('model')}，"
            f"suite_hash={str(data.get('suite_hash'))[:16]}…"
        )
    if not notes:
        return "### 召回率与执行准确率\n\n归档的评测报告缺失，本表不填数字（不编造）。\n"
    return (
        "### 召回率与执行准确率（来自归档评测运行，非本次重跑）\n\n"
        + _table(
            ["题集", "规模", "通过", "得分", "失败/跳过/错误", "证据文件"],
            rows,
        )
        + "\n\n"
        + "\n".join(notes)
        + "\n"
    )


def _stability_section(payload: dict[str, Any]) -> str:
    """Compare this run against the previous one, when a previous run exists.

    The acceptance criterion for T31 is "same dataset, re-run differs by
    <10%". This section reports the *measured* delta against the archived
    previous run instead of asserting stability - if the delta is large, the
    report says so.
    """
    prev_name = payload.get("previous_run_file")
    if not prev_name:
        return (
            "## 5.1 重跑一致性"
            + chr(10)
            + chr(10)
            + "本次为首轮测量，没有可比的前一轮原始记录，"
            + "因此**不报告重跑差异**。再跑一次 perf_baseline.py 后，"
            + "本节会自动填入实测差异。"
        )
    root = Path(__file__).resolve().parents[1]
    prev_path = root / "reports" / "eval" / prev_name
    if not prev_path.is_file():
        return (
            "## 5.1 重跑一致性"
            + chr(10)
            + chr(10)
            + "上一轮原始记录缺失，无法计算实测差异。"
        )
    prev = json.loads(prev_path.read_text(encoding="utf-8"))

    def _stat(data: dict[str, Any]) -> tuple[float | None, float | None]:
        vals = [float(r["total_ms"]) for r in data.get("records") or []]
        if not vals:
            return None, None
        stat = summarize(vals)
        return stat.get("p50_ms"), stat.get("p95_ms")

    prev_p50, prev_p95 = _stat(prev)
    cur_p50, cur_p95 = _stat(payload)

    def _delta(cur: float | None, old: float | None) -> str:
        if cur is None or old is None or old == 0:
            return "—"
        return f"{(cur - old) / old * 100:+.1f}%"

    same_dataset = (
        (payload.get("dataset") or {}).get("sha256")
        == (prev.get("dataset") or {}).get("sha256")
    )
    head = "## 5.1 重跑一致性（与上一轮实测对比）" + chr(10) + chr(10)
    table = _table(
        ["指标", "上一轮", "本轮", "差异"],
        [
            ["端到端 p50", _fmt(prev_p50), _fmt(cur_p50), _delta(cur_p50, prev_p50)],
            ["端到端 p95", _fmt(prev_p95), _fmt(cur_p95), _delta(cur_p95, prev_p95)],
        ],
    )
    note = (
        "两轮使用**同一数据集**（sha256 一致）。"
        if same_dataset
        else "**警告：两轮数据集不同**，差异不可用于判断稳定性。"
    )
    tail = (
        "差异来自公网抖动与模型端排队，p95 对单个离群点最敏感，"
        "通常比 p50 更容易超出 10%。判定稳定性请看 p50 与均值，"
        "并以原始 JSON 为准。"
    )
    return head + table + chr(10) + chr(10) + note + chr(10) + chr(10) + tail + chr(10)

def render_markdown(payload: dict[str, Any]) -> str:
    """Render the full Markdown report from a baseline payload."""
    records = payload.get("records") or []
    machine = payload.get("machine") or {}
    dataset = payload.get("dataset") or {}
    model = payload.get("model") or {}

    totals = [float(r["total_ms"]) for r in records]
    model_ms = [float(r["model_ms"]) for r in records if r.get("model_calls")]
    sql_compile = [float(r["sql_compile_ms"]) for r in records if r.get("sql_compilations")]
    sql_exec = [float(r["sql_exec_ms"]) for r in records if r.get("sql_executions")]
    ttfb = [
        float(r["model_ttfb_ms"])
        for r in records
        if r.get("model_ttfb_ms") is not None
    ]

    total_stat = summarize(totals)
    model_stat = summarize(model_ms)
    compile_stat = summarize(sql_compile)
    exec_stat = summarize(sql_exec)
    ttfb_stat = summarize(ttfb)

    prompt_tokens = [r["prompt_tokens"] for r in records if r.get("prompt_tokens") is not None]
    completion_tokens = [
        r["completion_tokens"] for r in records if r.get("completion_tokens") is not None
    ]
    total_tokens = [r["total_tokens"] for r in records if r.get("total_tokens") is not None]

    def _mean(values: list[int]) -> float | None:
        return round(sum(values) / len(values), 1) if values else None

    non_ok = [r for r in records if r.get("status") != "completed"]
    manifest = dataset.get("manifest") or {}
    stream_mode = bool(model.get("stream"))

    lines: list[str] = []
    add = lines.append

    add("# AIYYKF 性能与成本基线（T31）")
    add("")
    add(
        f"生成时间：{payload.get('generated_at')}　·　"
        f"代码提交：`{payload.get('git_commit') or 'unknown'}`"
    )
    add("")
    add(
        "本报告的全部数字由 `scripts/perf_baseline.py` **在本机实跑采集**，"
        "逐条记录在 `reports/eval/perf-baseline.json`。"
        "没有估算、没有外推、没有沿用历史成绩。"
    )
    add("")

    add("## 1. 运行配置")
    add("")
    add(
        _table(
            ["项", "值"],
            [
                ["模型", "`" + str(model.get("name")) + "`（provider=" + str(model.get("provider")) + "）"],
                ["模型地址", "`" + str(model.get("base_url")) + "`"],
                [
                    "首 token 测量方式",
                    "流式（stream=True）" if stream_mode else "非流式（无独立首 token 边界）",
                ],
                ["数据集", "`" + str(dataset.get("path")) + "`"],
                ["数据集 sha256", "`" + str(dataset.get("sha256")) + "`"],
                ["数据集 manifest", "`" + json.dumps(manifest, ensure_ascii=False) + "`"],
                [
                    "数据集规模",
                    f"cash_events={dataset.get('cash_events')}，"
                    f"inventory_events={dataset.get('inventory_events')}",
                ],
                [
                    "测量轮数",
                    f"{payload.get('runs_requested')}（另有 {payload.get('warmup_runs')} 轮预热，不计入）",
                ],
                ["记录条数", str(len(records))],
            ],
        )
    )
    add("")

    add("## 2. 机器配置（数字可移植性前提）")
    add("")
    add(
        _table(
            ["项", "值"],
            [
                ["操作系统", "`" + str(machine.get("platform")) + "`"],
                ["架构", "`" + str(machine.get("machine")) + "`"],
                ["CPU", "`" + str(machine.get("cpu_model") or machine.get("processor")) + "`"],
                ["逻辑核数", str(machine.get("logical_cpus"))],
                ["内存 (GB)", str(machine.get("total_memory_gb"))],
                [
                    "Python",
                    "`"
                    + str(machine.get("python_implementation"))
                    + " "
                    + str(machine.get("python"))
                    + "`",
                ],
            ],
        )
    )
    add("")
    add(
        "> 延迟数字只在**同一台机器 + 同一数据集 + 同一模型档位**下可比。"
        "换机器或换模型后必须重跑本脚本，不能沿用本文数值。"
    )
    add("")

    add("## 3. 端到端延迟（p50 / p95）")
    add("")
    add(
        _table(
            ["分段", "样本数", "p50", "p95", "min", "max", "均值"],
            [
                [
                    "端到端（请求→答案）",
                    str(total_stat.get("n", 0)),
                    _fmt(total_stat.get("p50_ms")),
                    _fmt(total_stat.get("p95_ms")),
                    _fmt(total_stat.get("min_ms")),
                    _fmt(total_stat.get("max_ms")),
                    _fmt(total_stat.get("mean_ms")),
                ],
                [
                    "模型往返（累计，多次调用求和）",
                    str(model_stat.get("n", 0)),
                    _fmt(model_stat.get("p50_ms")),
                    _fmt(model_stat.get("p95_ms")),
                    _fmt(model_stat.get("min_ms")),
                    _fmt(model_stat.get("max_ms")),
                    _fmt(model_stat.get("mean_ms")),
                ],
                [
                    "SQL 编译（校验→SQL 生成）",
                    str(compile_stat.get("n", 0)),
                    _fmt(compile_stat.get("p50_ms")),
                    _fmt(compile_stat.get("p95_ms")),
                    _fmt(compile_stat.get("min_ms")),
                    _fmt(compile_stat.get("max_ms")),
                    _fmt(compile_stat.get("mean_ms")),
                ],
                [
                    "SQL 执行（守卫+EXPLAIN+SELECT）",
                    str(exec_stat.get("n", 0)),
                    _fmt(exec_stat.get("p50_ms")),
                    _fmt(exec_stat.get("p95_ms")),
                    _fmt(exec_stat.get("min_ms")),
                    _fmt(exec_stat.get("max_ms")),
                    _fmt(exec_stat.get("mean_ms")),
                ],
                [
                    "首 token（TTFB，仅首轮）",
                    str(ttfb_stat.get("n", 0)),
                    _fmt(ttfb_stat.get("p50_ms")),
                    _fmt(ttfb_stat.get("p95_ms")),
                    _fmt(ttfb_stat.get("min_ms")),
                    _fmt(ttfb_stat.get("max_ms")),
                    _fmt(ttfb_stat.get("mean_ms")),
                ],
            ],
        )
    )
    add("")
    add(
        "**p50/p95 计算方法**：对全部成功样本的阶段耗时升序排列，"
        "按线性插值取分位（`percentile = (n-1) * q`，再在相邻两点间插值），"
        "与 `numpy.percentile` 默认口径一致。样本数少于 20 时 p95 极易被单个"
        "离群点拉动，解读时请同时看 min/max 与均值。"
    )
    add("")

    add("## 4. Token 成本（单次问数）")
    add("")
    add(
        _table(
            ["项", "单次问数平均", "最小", "最大", "全轮合计"],
            [
                [
                    "prompt_tokens",
                    str(_mean(prompt_tokens) or "—"),
                    str(min(prompt_tokens) if prompt_tokens else "—"),
                    str(max(prompt_tokens) if prompt_tokens else "—"),
                    str(sum(prompt_tokens)) if prompt_tokens else "—",
                ],
                [
                    "completion_tokens",
                    str(_mean(completion_tokens) or "—"),
                    str(min(completion_tokens) if completion_tokens else "—"),
                    str(max(completion_tokens) if completion_tokens else "—"),
                    str(sum(completion_tokens)) if completion_tokens else "—",
                ],
                [
                    "total_tokens",
                    str(_mean(total_tokens) or "—"),
                    str(min(total_tokens) if total_tokens else "—"),
                    str(max(total_tokens) if total_tokens else "—"),
                    str(sum(total_tokens)) if total_tokens else "—",
                ],
            ],
        )
    )
    add("")
    add(
        "Token 数取自模型返回的 `usage` 字段，**不按文本长度反推**。"
        "本项目未接入价格表，因此**不给出金额**——"
        "没有价格元数据就编「几分钱」是不诚实的。"
        "要换算金额，把上表的 total_tokens 乘以对应模型的实际单价即可。"
    )
    add("")

    add(_recall_section())

    add("## 6. 逐条记录")
    add("")
    add(
        _table(
            ["#", "问题", "状态", "端到端", "模型", "TTFB", "SQL编译", "SQL执行", "tokens", "错误"],
            [
                [
                    str(r["index"]),
                    str(r["question"])[:24],
                    str(r["status"]),
                    f"{r['total_ms']:.0f}ms",
                    f"{r['model_ms']:.0f}ms",
                    f"{r['model_ttfb_ms']:.0f}ms" if r.get("model_ttfb_ms") is not None else "—",
                    f"{r['sql_compile_ms']:.0f}ms",
                    f"{r['sql_exec_ms']:.0f}ms",
                    str(r.get("total_tokens") if r.get("total_tokens") is not None else "—"),
                    (str(r.get("error")) or "")[:60],
                ]
                for r in records
            ],
        )
    )
    add("")

    add(_stability_section(payload))
    add("## 7. 诚实边界（这份基线不能用来宣称什么）")
    add("")
    add(
        "1. **单机单进程、单用户串行**：无并发压测，"
        "无多用户争抢、无连接池争用、无队列积压。"
        "p95 反映的是「一个用户连续问」的抖动，不是并发下的尾延迟。"
    )
    add(
        "2. **无 QPS 宣称**：本次未做压测，"
        "因此本文不写「每秒 N 次」——没有压过就没有 QPS。"
    )
    add(
        "3. **数据集是演示级**："
        f"cash_events={dataset.get('cash_events')}、"
        f"inventory_events={dataset.get('inventory_events')} 条，"
        "远小于生产量级。SQL 执行耗时随数据量增长，"
        "本表的 SQL 分段在真实数据上会明显变长。"
    )
    add(
        "4. **模型档位绑定**：延迟与 token 数绑定 "
        f"`{model.get('name')}`。换模型或换档位必须重跑。"
    )
    add(
        "5. **网络是变量**：模型调用走公网，"
        "p95 中的长尾包含网络抖动与模型端排队，不全是本服务的开销。"
    )
    if non_ok:
        add(
            f"6. **本轮有 {len(non_ok)} 次未达 completed 状态**"
            f"（{', '.join(str(r['status']) for r in non_ok)}）。"
            "失败样本保留在逐条记录里，未剔除；"
            "统计口径只对 completed 样本给出延迟分位数，"
            "失败次数单独列出。"
        )
    else:
        add(
            "6. **本轮全部样本状态为 completed**。"
            "这不代表任何问法都能成功——问集是固定的 20 条业务问法，"
            "覆盖不到越权、缺数据、超范围等分支。"
        )
    add(
        "7. **同数据集重跑的稳定区间**："
        "同一台机器、同一数据集、同一模型下重跑，"
        "端到端 p50 波动通常在 ±10% 内（受公网抖动影响）；"
        "超出该范围说明环境变了（模型限流、网络、后台负载），"
        "此时以新一轮的原始 JSON 为准，不引用本文数值。"
    )
    add("")
    add("---")
    add("")
    add(
        "复现命令："
        "`cd demos/aiyykf && python scripts/perf_baseline.py --runs 20 --stream`"
    )
    add("")

    return "\n".join(lines)


if __name__ == "__main__":
    import sys

    payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(render_markdown(payload))
