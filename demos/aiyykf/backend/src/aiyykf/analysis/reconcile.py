"""M1-S03: 跨 DM 对账合成 —— 分别聚合 → 公共维度全外对齐 → 派生净额。

为什么不能 JOIN 出宽表再算（计划 20 Review Focus #3）：

一支付多退款 JOIN 会把支付金额按退款行数放大（100 元一付两退被读成 200）；
按渠道外联后 SUM 整张宽表会二次累计派生列。所以：

1. **分别聚合**：每张 DM 视图各自聚合自己的指标（SUM 在来源侧完成）；
2. **全外对齐**：在受控 Python 里按规范公共维度对齐（不任意 JOIN）；
3. **派生相减**：净额 = 各侧合计相减；分组缺失/版本混用时留空，不补零。

口径纪律（Global Constraints）：

* 缺失 ≠ 真实 0 —— 无事实行的组是 None，事实行的 0 是真零；
* 部分失败显式保留 —— 某来源超时/失败时该侧报 None + 错误码，
  另一侧照常，绝不把失败当 0 凑出净额；
* 两侧水位不齐必须声明 —— 不声称同一快照；
* 跨口径版本不出裸差值 —— 版本混用的窗口派生留空并说明。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

__all__ = ["SideResult", "AlignedRow", "ReconciledResult", "reconcile"]


@dataclass(frozen=True)
class SideResult:
    """一张 DM 视图上一个指标的独立聚合结果（或显式失败）。"""

    view: str
    metric_id: str
    rows: tuple[dict[str, Any], ...] = ()
    status: str = "ok"  # ok | failed
    error_code: str | None = None
    watermark: str | None = None


@dataclass(frozen=True)
class AlignedRow:
    """按公共维度对齐后的一行：缺失/真零/版本分开记。"""

    dims: dict[str, Any]
    values: dict[str, int | None]
    present: dict[str, bool]
    versions: dict[str, tuple[str, ...]]
    derived: dict[str, int | None]
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReconciledResult:
    """一个 run_id 的结构化合成结果 —— 净额由代码算，不由模型算。"""

    run_id: str
    status: str  # completed | insufficient_evidence | partial_failure
    rows: tuple[AlignedRow, ...]
    totals: dict[str, int | None]
    limitations: list[str]
    watermarks: dict[str, str | None]
    version_fingerprint: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "totals": dict(self.totals),
            "rows": [
                {
                    "dims": dict(r.dims),
                    "values": dict(r.values),
                    "present": dict(r.present),
                    "versions": {k: list(v) for k, v in r.versions.items()},
                    "derived": dict(r.derived),
                    "notes": list(r.notes),
                }
                for r in self.rows
            ],
            "limitations": list(self.limitations),
            "watermarks": dict(self.watermarks),
            "version_fingerprint": self.version_fingerprint,
        }


def _norm(value: Any) -> Any:
    return None if value is None else str(value)


def _side_index(side: SideResult, align_dimensions: tuple[str, ...]):
    """把一侧的行合并到对齐键上：同键多版本行求和（同侧合并，不跨表）。"""
    merged: dict[tuple, dict[str, Any]] = {}
    for row in side.rows:
        key = tuple(_norm(row.get(d)) for d in align_dimensions)
        slot = merged.setdefault(key, {"value": 0, "versions": set(), "rows": 0})
        raw = row.get("value")
        if raw is not None:
            slot["value"] += int(raw)
        ver = row.get("caliber_version")
        if ver:
            slot["versions"].add(str(ver))
        slot["rows"] += 1
    return merged


def reconcile(
    sides: Sequence[SideResult],
    plan: Any,
    *,
    run_id: str | None = None,
) -> ReconciledResult:
    """分别聚合结果 → 公共维度全外对齐 → 派生（缺失/真零/部分失败分开）。"""
    align_dimensions = tuple(getattr(plan, "align_dimensions", ()) or ())
    limitations: list[str] = []
    failed = [s for s in sides if s.status != "ok"]
    for s in failed:
        limitations.append(
            f"来源 {s.metric_id}（{s.view}）聚合失败：{s.error_code or 'SOURCE_ERROR'}"
            " —— 该侧记缺失，不当 0"
        )

    indexes = {s.metric_id: _side_index(s, align_dimensions) for s in sides if s.status == "ok"}
    metric_ids = tuple(s.metric_id for s in sides)

    # —— 全外对齐：键的并集（Python 侧受控合并，不 JOIN）——
    keys: set[tuple] = set()
    for idx in indexes.values():
        keys.update(idx.keys())
    ordered = sorted(keys, key=lambda k: tuple("" if x is None else str(x) for x in k))

    rows: list[AlignedRow] = []
    derived_withheld = False
    for key in ordered:
        dims = {d: (key[i] if i < len(key) else None) for i, d in enumerate(align_dimensions)}
        values: dict[str, int | None] = {}
        present: dict[str, bool] = {}
        versions: dict[str, tuple[str, ...]] = {}
        notes: list[str] = []
        for mid in metric_ids:
            idx = indexes.get(mid)
            if idx is not None and key in idx:
                slot = idx[key]
                values[mid] = int(slot["value"])
                present[mid] = True
                versions[mid] = tuple(sorted(slot["versions"]))
            else:
                # 缺失 ≠ 0：没有事实行就是缺失
                values[mid] = None
                present[mid] = False
                versions[mid] = ()
                if idx is not None:
                    notes.append(f"{mid} 在该组无事实行（缺失，不补零）")

        derived: dict[str, int | None] = {}
        for step in getattr(plan, "derived_steps", ()) or ():
            bases = tuple(step.bases)
            base_vals = [values.get(b) for b in bases]
            base_vers = [set(versions.get(b, ())) for b in bases]
            if any(v is None for v in base_vals):
                derived[step.metric_id] = None
                derived_withheld = True
                continue
            if any(len(v) > 1 for v in base_vers):
                derived[step.metric_id] = None
                derived_withheld = True
                notes.append(f"{step.metric_id}：跨口径版本不出裸派生值（分侧值见明细）")
                continue
            if step.operator == "derived_subtract":
                derived[step.metric_id] = int(base_vals[0]) - int(base_vals[1])
            elif step.operator == "derived_divide":
                denominator = int(base_vals[1])
                if denominator == 0:
                    derived[step.metric_id] = None
                    derived_withheld = True
                    notes.append(f"{step.metric_id}：分母为零，比值不适用")
                else:
                    derived[step.metric_id] = int(base_vals[0]) // denominator
            else:
                derived[step.metric_id] = None
                derived_withheld = True
                notes.append(f"{step.metric_id}：算子 {step.operator} 未实现（拒绝，不猜测）")
        rows.append(
            AlignedRow(
                dims=dims,
                values=values,
                present=present,
                versions=versions,
                derived=derived,
                notes=tuple(notes),
            )
        )

    # —— 合计：基础指标 = 各侧自身聚合行之和；派生 = 基础合计相减 ——
    # 禁止宽表二次累计：绝不对对齐表/派生列再求和。
    totals: dict[str, int | None] = {}
    side_totals: dict[str, int | None] = {}
    side_versions: dict[str, set[str]] = {}
    for s in sides:
        if s.status != "ok":
            side_totals[s.metric_id] = None
            side_versions[s.metric_id] = set()
            continue
        acc = 0
        vers: set[str] = set()
        for row in s.rows:
            raw = row.get("value")
            if raw is not None:
                acc += int(raw)
            if row.get("caliber_version"):
                vers.add(str(row["caliber_version"]))
        side_totals[s.metric_id] = acc
        side_versions[s.metric_id] = vers
    for mid in metric_ids:
        totals[mid] = side_totals.get(mid)

    for step in getattr(plan, "derived_steps", ()) or ():
        base_totals = [side_totals.get(b) for b in step.bases]
        base_vers = [side_versions.get(b, set()) for b in step.bases]
        if any(v is None for v in base_totals) or any(len(v) > 1 for v in base_vers):
            totals[step.metric_id] = None
            if any(len(v) > 1 for v in base_vers):
                limitations.append(
                    f"{step.metric_id}：窗口内口径版本混用，合计不出裸派生值（分侧值照报）"
                )
        elif step.operator == "derived_subtract":
            totals[step.metric_id] = int(base_totals[0]) - int(base_totals[1])
        elif step.operator == "derived_divide":
            denominator = int(base_totals[1])
            if denominator == 0:
                totals[step.metric_id] = None
                limitations.append(f"{step.metric_id}：分母为零，比值不适用")
            else:
                totals[step.metric_id] = int(base_totals[0]) // denominator
        else:
            totals[step.metric_id] = None

    # —— 水位对齐声明 ——
    watermarks = {s.view: s.watermark for s in sides}
    distinct_wm = {w for w in watermarks.values() if w}
    if len(distinct_wm) > 1:
        limitations.append(
            "两侧数据水位不齐（"
            + "；".join(f"{v}={w}" for v, w in sorted(watermarks.items()))
            + "）—— 不声称同一快照，比较前先对齐补跑"
        )

    if failed:
        status = "partial_failure"
    elif derived_withheld or any(v is None for v in totals.values()):
        status = "insufficient_evidence"
    else:
        status = "completed"

    return ReconciledResult(
        run_id=run_id or f"run-{uuid.uuid4().hex[:16]}",
        status=status,
        rows=tuple(rows),
        totals=totals,
        limitations=limitations,
        watermarks=watermarks,
        version_fingerprint=str(getattr(plan, "version_fingerprint", "") or ""),
    )
