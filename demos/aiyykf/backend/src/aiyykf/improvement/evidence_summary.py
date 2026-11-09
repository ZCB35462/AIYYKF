"""E03: 当前验收摘要与单一事实源 —— 只从已验证产物投影，拒绝伪最新数字。

这个模块回答一个问题：**今天到底哪些验收项过了、证据是什么**。

规矩（计划 15 Task E03 + Global Constraints）：

* 只从**已验证的测试/评测产物**投影 —— 每条证据带实际命令、退出码、
  运行日期、执行身份（real/stub/test-double）与来源路径（direct/retrieval/
  http/ui/manual）；不手写"最新数字"；
* metadata 不全 → 列 **NOT RUN**，不冒充通过；未运行/跳过单列明细；
* **历史成绩必须带日期与套件名**（旧 40/40、1578 等不得写成今日成绩，
  不同套件/日期分开列）；
* mock/stub 不得标 real（身份不可混写）；
* **关键面（金额/权限/版本/状态机）硬失败单独阻断** —— 平均分达标不能
  掩盖关键失败，这种输入直接拒绝生成摘要；
* 缺依赖却标 pass 一律拒绝 —— 依赖不全是"没测"，不是"过了"。

拒绝不是刁难：摘要一旦生成就会被 README/验收矩阵/面试包引用，
一个混进去的假数字会一路冒充证据。宁可拒绝生成。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

__all__ = [
    "SUMMARY_SCHEMA_VERSION",
    "VALID_STATUSES",
    "VALID_EXECUTION_KINDS",
    "VALID_SOURCE_PATHS",
    "CRITICAL_SURFACES",
    "SummaryError",
    "EvidenceEntry",
    "AcceptanceMatrix",
    "EvidenceSummary",
    "build_summary",
    "render_acceptance_markdown",
    "facts_document",
]

SUMMARY_SCHEMA_VERSION = 1

VALID_STATUSES = ("pass", "fail", "not_run", "skip", "not_implemented")
VALID_EXECUTION_KINDS = ("real", "stub", "test-double")
VALID_SOURCE_PATHS = ("direct", "retrieval", "http", "ui", "manual")

#: 关键面 —— 这些面的硬失败单独阻断验收，不许被平均分掩盖。
CRITICAL_SURFACES = ("amount", "permission", "version", "state-machine")

#: 证据里出现这些标记而声称 real = 身份混写（mock 标 real）。
_STUB_MARKERS = ("stub", "mock", "test-double", "test_double", "fake", "替身", "模拟", "double")

#: pass 需要齐备的运行元数据 —— 缺任何一项就是"没测"，列 NOT RUN。
_REQUIRED_PASS_METADATA = ("run_at", "command", "execution_kind", "source_path")


class SummaryError(RuntimeError):
    """摘要输入不可信 —— 拒绝生成，不生成会撒谎的摘要。"""


@dataclass(frozen=True)
class EvidenceEntry:
    """一条验收证据（对应一个 AC/验收项的一次实际运行或明确的未运行）。"""

    item_id: str
    status: str
    label: str = ""
    evidence_kind: str = ""  # unit-test | eval-report | http | ui | manual ...
    command: str = ""
    exit_code: int | None = None
    run_at: str = ""  # ISO 日期 —— 历史成绩必须带
    execution_kind: str = ""  # real | stub | test-double
    source_path: str = ""  # direct | retrieval | http | ui | manual
    critical: tuple[str, ...] = ()  # 本条覆盖的关键面（amount/permission/...）
    counts: Mapping[str, int] | None = None  # collected/passed/failed/skipped
    score: float | None = None
    score_numerator: int | None = None
    score_denominator: int | None = None
    suite: str = ""
    dependencies: tuple[str, ...] = ()
    fingerprints: Mapping[str, str] = field(default_factory=dict)
    notes: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "label": self.label,
            "status": self.status,
            "evidence_kind": self.evidence_kind,
            "command": self.command,
            "exit_code": self.exit_code,
            "run_at": self.run_at,
            "execution_kind": self.execution_kind,
            "source_path": self.source_path,
            "critical": list(self.critical),
            "counts": dict(self.counts) if self.counts else None,
            "score": self.score,
            "score_numerator": self.score_numerator,
            "score_denominator": self.score_denominator,
            "suite": self.suite,
            "dependencies": list(self.dependencies),
            "fingerprints": dict(self.fingerprints),
            "notes": self.notes,
        }


@dataclass(frozen=True)
class AcceptanceMatrix:
    """一次摘要的输入：证据条目 + 依赖可用性 + 调用方声称的总分。"""

    entries: tuple[EvidenceEntry, ...]
    available_dependencies: frozenset[str] = frozenset()
    #: 调用方声称的总分/平均分 —— 只用来识别"均分掩盖关键失败"，
    #: 摘要里的实际数字一律来自证据条目。
    claimed_score: float | None = None
    pass_threshold: float = 0.9


def _validate_entry(entry: EvidenceEntry) -> None:
    if entry.status not in VALID_STATUSES:
        raise SummaryError(
            f"{entry.item_id}: 未知状态 {entry.status!r}（合法：{VALID_STATUSES}）"
        )
    if entry.execution_kind and entry.execution_kind not in VALID_EXECUTION_KINDS:
        raise SummaryError(
            f"{entry.item_id}: 未知执行身份 {entry.execution_kind!r}"
            f"（合法：{VALID_EXECUTION_KINDS}）—— 身份必须显式，不可混写"
        )
    if entry.source_path and entry.source_path not in VALID_SOURCE_PATHS:
        raise SummaryError(
            f"{entry.item_id}: 未知来源路径 {entry.source_path!r}"
            f"（合法：{VALID_SOURCE_PATHS}）"
        )
    for surface in entry.critical:
        if surface not in CRITICAL_SURFACES:
            raise SummaryError(
                f"{entry.item_id}: 未知关键面 {surface!r}（合法：{CRITICAL_SURFACES}）"
            )
    # 规则：历史成绩必须带日期 —— 没日期的分数就是"旧成绩冒充今日"
    if entry.score is not None and not entry.run_at:
        raise SummaryError(
            f"{entry.item_id}: 历史成绩 {entry.score} 未带运行日期 —— "
            "旧 40/40、1578 之类的历史数字不得写成今日成绩；补 run_at 或删分数"
        )
    # 规则：不一致计数 —— collected 必须等于 passed+failed+skipped
    if entry.counts:
        c = dict(entry.counts)
        collected = c.get("collected")
        total = c.get("passed", 0) + c.get("failed", 0) + c.get("skipped", 0)
        if collected is not None and collected != total:
            raise SummaryError(
                f"{entry.item_id}: 计数不一致 —— collected={collected} "
                f"但 passed+failed+skipped={total}；对不上账的数字不能进摘要"
            )
    # 规则：mock/stub 不得标 real
    if entry.execution_kind == "real":
        haystack = f"{entry.evidence_kind} {entry.notes} {entry.command}".lower()
        for marker in _STUB_MARKERS:
            if marker in haystack:
                raise SummaryError(
                    f"{entry.item_id}: 声称 execution_kind=real 但证据带 "
                    f"{marker!r} 标记 —— mock/stub/test-double 不得冒充真实执行"
                )


def build_summary(matrix: AcceptanceMatrix) -> "EvidenceSummary":
    """校验证据矩阵并投影当前摘要。不可信输入一律拒绝（SummaryError）。"""
    if not matrix.entries:
        raise SummaryError("证据矩阵为空 —— 没有证据就没有摘要")
    for entry in matrix.entries:
        _validate_entry(entry)

    by_id = {e.item_id: e for e in matrix.entries}
    if len(by_id) != len(matrix.entries):
        raise SummaryError("证据矩阵里有重复 item_id —— 逐项报告会互相覆盖")

    # 规则：缺依赖却标 pass —— 依赖不全是"没测"，不是"过了"
    for entry in matrix.entries:
        if entry.status != "pass":
            continue
        missing = []
        for dep in entry.dependencies:
            dep_entry = by_id.get(dep)
            if dep_entry is not None:
                if dep_entry.status != "pass":
                    missing.append(f"{dep}({dep_entry.status})")
            elif dep not in matrix.available_dependencies:
                missing.append(dep)
        if missing:
            raise SummaryError(
                f"{entry.item_id}: 标 pass 但依赖缺失 {missing} —— "
                "缺依赖必须标 not_run，不许冒充通过"
            )

    # 规则：关键面硬失败单独阻断 —— 平均分达标不能掩盖关键失败
    critical_failures = [
        e
        for e in matrix.entries
        if e.status == "fail" and any(s in CRITICAL_SURFACES for s in e.critical)
    ]
    if critical_failures and matrix.claimed_score is not None:
        if matrix.claimed_score >= matrix.pass_threshold:
            ids = [e.item_id for e in critical_failures]
            raise SummaryError(
                f"关键面硬失败 {ids} 但声称总分 {matrix.claimed_score} 达标 —— "
                "关键金额/权限/版本失败单独阻断，不许用平均分掩盖；摘要拒绝生成"
            )

    # metadata 不全的 pass → 列 NOT RUN（缺什么记什么）
    items: list[dict[str, Any]] = []
    demoted: list[str] = []
    for entry in matrix.entries:
        row = entry.as_dict()
        if entry.status == "pass":
            missing = [m for m in _REQUIRED_PASS_METADATA if not getattr(entry, m)]
            if missing:
                row["status"] = "not_run"
                row["notes"] = (
                    (entry.notes + "；" if entry.notes else "")
                    + f"metadata 不全（缺 {','.join(missing)}）—— 列 NOT RUN，不冒充通过"
                )
                demoted.append(entry.item_id)
        items.append(row)

    totals: dict[str, int] = {s: 0 for s in VALID_STATUSES}
    for row in items:
        totals[row["status"]] += 1

    if totals["fail"] > 0:
        overall = "fail"
    elif totals["pass"] == len(items):
        overall = "pass"
    else:
        overall = "incomplete"

    # 历史成绩：只收带日期 + 套件名的，按（套件，日期）分开列
    historical = tuple(
        {
            "suite": row["suite"],
            "score": row["score"],
            "score_numerator": row["score_numerator"],
            "score_denominator": row["score_denominator"],
            "run_at": row["run_at"],
        }
        for row in items
        if row["score"] is not None
    )

    fingerprints: dict[str, str] = {}
    for entry in matrix.entries:
        fingerprints.update(entry.fingerprints)

    return EvidenceSummary(
        items=tuple(items),
        totals=totals,
        overall=overall,
        historical_scores=historical,
        fingerprints=fingerprints,
        demoted_to_not_run=tuple(demoted),
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


@dataclass(frozen=True)
class EvidenceSummary:
    """投影出的当前摘要 —— FACTS.json 与 acceptance.md 的共同来源。"""

    items: tuple[dict[str, Any], ...]
    totals: dict[str, int]
    overall: str
    historical_scores: tuple[dict[str, Any], ...]
    fingerprints: dict[str, str]
    demoted_to_not_run: tuple[str, ...] = ()
    generated_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SUMMARY_SCHEMA_VERSION,
            "generated_at": self.generated_at,
            "overall": self.overall,
            "totals": dict(self.totals),
            "items": [dict(i) for i in self.items],
            "historical_scores": [dict(h) for h in self.historical_scores],
            "fingerprints": dict(self.fingerprints),
            "demoted_to_not_run": list(self.demoted_to_not_run),
        }


def render_acceptance_markdown(
    summary: EvidenceSummary,
    *,
    title: str = "M0 当前验收摘要",
    run_commands: Sequence[str] = (),
    not_implemented: Mapping[str, str] | None = None,
    notes: Sequence[str] = (),
) -> str:
    """把摘要渲染成 acceptance.md —— 数字全部来自摘要，不手写。"""
    lines: list[str] = [f"# {title}", ""]
    lines.append(f"- 生成时间（UTC）：{summary.generated_at}")
    lines.append(f"- 整体结论：**{summary.overall}**")
    lines.append(
        "- 计数："
        + "，".join(f"{k}={v}" for k, v in summary.totals.items() if v)
    )
    for name, value in sorted(summary.fingerprints.items()):
        lines.append(f"- {name}：{value}")
    if run_commands:
        lines.append("")
        lines.append("## 实际运行命令")
        for cmd in run_commands:
            lines.append(f"- `{cmd}`")
    lines.append("")
    lines.append("## 逐项证据")
    lines.append("")
    lines.append(
        "| 项 | 状态 | 证据 | 命令 | 退出码 | 指纹 | 运行日期 | 执行身份/来源 | 关键面 | 备注 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for row in summary.items:
        fp = "; ".join(
            f"{k}={v}" for k, v in sorted((row.get("fingerprints") or {}).items())
        )
        lines.append(
            "| {item} | {status} | {kind} | `{cmd}` | {code} | {fp} | {when} | "
            "{exe}/{src} | {crit} | {notes} |".format(
                item=row["item_id"],
                status=row["status"],
                kind=row["evidence_kind"] or "-",
                cmd=(row["command"] or "-").replace("|", "/"),
                code=row["exit_code"] if row["exit_code"] is not None else "-",
                fp=(fp or "（同页首）").replace("|", "/"),
                when=row["run_at"] or "-",
                exe=row["execution_kind"] or "-",
                src=row["source_path"] or "-",
                crit=",".join(row["critical"]) or "-",
                notes=(row["notes"] or "-").replace("|", "/"),
            )
        )
    if summary.historical_scores:
        lines.append("")
        lines.append("## 历史成绩（带日期，仅存档引用 —— 不是今日成绩）")
        lines.append("")
        lines.append("| 套件 | 成绩 | 运行日期 |")
        lines.append("|---|---|---|")
        for h in summary.historical_scores:
            score = h["score"]
            if h["score_numerator"] is not None and h["score_denominator"] is not None:
                score = f"{h['score_numerator']}/{h['score_denominator']}"
            lines.append(f"| {h['suite'] or '-'} | {score} | {h['run_at']} |")
    if not_implemented:
        lines.append("")
        lines.append("## 未实施项（不得混入通过率）")
        lines.append("")
        lines.append("| 项 | 状态说明 |")
        lines.append("|---|---|")
        for item_id, why in not_implemented.items():
            lines.append(f"| {item_id} | {why} |")
    if notes:
        lines.append("")
        lines.append("## 说明")
        for n in notes:
            lines.append(f"- {n}")
    lines.append("")
    return "\n".join(lines)


def facts_document(
    summary: EvidenceSummary,
    *,
    source: str = "reports/m0/acceptance.md",
) -> str:
    """单一事实源（FACTS.json）—— README/验收矩阵/面试包的数字从这里引用。"""
    doc = summary.as_dict()
    doc["source"] = source
    doc["policy"] = (
        "数字只从已验证产物投影；历史成绩带日期单列；metadata 不全列 NOT RUN；"
        "关键面硬失败不被平均分掩盖"
    )
    return json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True)
