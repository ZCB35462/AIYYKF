"""M2 O01：营销净收款专题与可比对账。

**差额只来自两处**：已发布 DM 的受控运行（主侧）与独立权威对照（参考侧）。
参考源必须携带来源/期间/范围/版本/单位/批次/权限；缺一即拒。

硬规则（23 计划 Global Constraints / Review Focus #1）：
- 参考报表**期间/口径不同 → 拒绝给净差**（delta_cents=None，只给原因）；
- 无权参考源 → 显式拒绝（不披露内容）；
- 负数/零/缺失分开记：缺失≠0，不补零；
- 未知差额**不编原因** —— 只标「待核查」，成因未经证实不下结论；
- 贡献是**统计贡献**，不作因果解释、不称投入产出；
- 无对应明细单据不声称单据级对账；批次/水位不同 → 严格限制对账。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

__all__ = [
    "ReferenceLine",
    "ReferenceReport",
    "ReconciliationError",
    "build_marketing_topic",
    "reconcile",
]

_CONTRIB_NOTE = "统计贡献（不作因果解释）"


class ReconciliationError(ValueError):
    """参考对照不完整/无权 —— 显式拒绝，失败关闭。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ReferenceLine:
    """独立权威对照的一行（参考报表的一格）。"""

    metric_id: str
    version: str  # 该行口径版本（对照自己的口径依据，逐行声明）
    value: int | None  # 整数分；None=缺失（缺失≠0，不补零）
    scope: str = "all"  # "all" 或 "channel=线上" / "region=华东"
    rule_id: str = ""  # 差额解释引用的规则（可追到规则才解释）
    rule_note: str = ""
    document_ref: str = ""  # 明细单据引用；无则不声称单据级对账


@dataclass(frozen=True)
class ReferenceReport:
    """独立权威对照（参考报表）：来源/期间/范围/版本/单位/批次/权限缺一不可。"""

    source: str
    period: tuple[str, str]  # 左闭右开 [start, end)
    scope: str
    version: str
    unit: str
    batch: str  # 批次/水位
    access_scopes: tuple[str, ...] = ()
    lines: tuple[ReferenceLine, ...] = ()


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _primary_value(run: Any, metric_id: str, scope: str) -> int | None:
    """主侧取值：totals（all）或 rows 分解（dim=value）；缺失返回 None。"""
    if scope == "all":
        value = (getattr(run, "totals", None) or {}).get(metric_id)
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    dim, _, wanted = scope.partition("=")
    if not dim or not wanted:
        return None
    total: int | None = None
    for row in getattr(run, "rows", None) or []:
        if not isinstance(row, dict):
            continue
        dims = row.get("dims") if isinstance(row.get("dims"), dict) else {
            k: v for k, v in row.items() if k not in ("values", "present", "derived", "notes")
        }
        if str(dims.get(dim) or "") != wanted:
            continue
        values = row.get("values") if isinstance(row.get("values"), dict) else row
        value = values.get(metric_id)
        if value is None:
            continue  # 缺失不补零
        total = (total or 0) + int(value)
    return total


def reconcile(primary_run: Any, reference: ReferenceReport, ctx: Any) -> dict[str, Any]:
    """主侧（已发布 DM 运行）× 参考对照 → 可比性/差额/解释/证据。

    不可比 → 不给净差（delta_cents=None），只给原因；
    可比 → 负数/零/缺失分开记，未知差额不编原因。
    """
    # —— 参考源完整性：来源/期间/范围/版本/单位/批次/权限 ——
    missing = [
        name
        for name in ("source", "scope", "version", "unit", "batch")
        if not str(getattr(reference, name, "") or "").strip()
    ]
    period = tuple(getattr(reference, "period", ()) or ())
    if len(period) != 2 or not all(str(p).strip() for p in period):
        missing.append("period")
    if not reference.access_scopes:
        missing.append("access_scopes")
    if missing:
        raise ReconciliationError(
            "REFERENCE_INCOMPLETE",
            f"参考对照缺字段 {sorted(missing)} —— 元数据不全的对照不参与对账",
        )
    identity = getattr(ctx, "identity", None)
    scopes = frozenset(getattr(identity, "data_scopes", ()) or ())
    allowed = {s for s in reference.access_scopes if s}
    if not (scopes & allowed or "*" in scopes):
        raise ReconciliationError(
            "REFERENCE_UNAUTHORIZED", "无权访问该参考对照 —— 拒绝对账（不披露内容）"
        )

    run_period = getattr(primary_run, "period_or_as_of", None) or {}
    run_pair = (str(run_period.get("start") or ""), str(run_period.get("end") or ""))
    versions = dict(getattr(primary_run, "metric_versions", None) or {})

    # —— 可比性门禁（Review Focus #1：期间/口径不同 → 拒绝给净差）——
    reasons: list[str] = []
    if period != run_pair:
        reasons.append(
            f"期间不同（参考 {period[0]}~{period[1]} ≠ 运行 {run_pair[0]}~{run_pair[1]}）"
            "——不可比，不给净差"
        )
    for line in reference.lines:
        run_ver = versions.get(line.metric_id)
        if run_ver is None:
            reasons.append(f"口径版本未知（{line.metric_id}）——不可比，不给净差")
        elif str(run_ver) != str(line.version):
            reasons.append(
                f"口径版本不同（{line.metric_id}：{line.version} ≠ {run_ver}）"
                "——不可比，不给净差"
            )
    if str(reference.unit) != "cent":
        reasons.append(f"单位不同（参考 {reference.unit} ≠ 运行 cent）——不可比，不给净差")

    evidence = {
        "primary": {
            "source": "已发布 DM 受控运行",
            "run_id": str(getattr(primary_run, "run_id", "") or ""),
            "dataset_id": str(getattr(primary_run, "dataset_id", "") or ""),
            "period": {"start": run_pair[0], "end": run_pair[1]},
            "versions": versions,
        },
        "reference": {
            "source": reference.source,
            "period": {"start": str(period[0]), "end": str(period[1])},
            "scope": reference.scope,
            "version": reference.version,
            "unit": reference.unit,
            "batch": reference.batch,
        },
    }

    if reasons:
        return {
            "comparable": False,
            "delta_cents": None,
            "lines": [],
            "explained": [],
            "unexplained": [],
            "contributions": {"kind": "statistical", "note": _CONTRIB_NOTE, "by_scope": []},
            "reasons": _dedupe(reasons),
            "limitations": [],
            "level": "none",
            "evidence": evidence,
        }

    # —— 逐行核对：负数/零/缺失分开记 ——
    lines_out: list[dict[str, Any]] = []
    explained: list[dict[str, Any]] = []
    unexplained: list[dict[str, Any]] = []
    present: list[int] = []
    for line in reference.lines:
        primary_value = _primary_value(primary_run, line.metric_id, line.scope)
        entry: dict[str, Any] = {
            "metric_id": line.metric_id,
            "scope": line.scope,
            "primary": primary_value,
            "reference": line.value,
            "rule_id": line.rule_id,
            "rule_note": line.rule_note,
            "document_ref": line.document_ref,
        }
        if primary_value is None or line.value is None:
            entry["delta_cents"] = None
            entry["state"] = "missing"  # 缺失≠0，不补零
        else:
            delta = int(primary_value) - int(line.value)
            entry["delta_cents"] = delta
            if delta == 0:
                entry["state"] = "zero"
            elif line.rule_id:
                entry["state"] = "explained"
                explained.append(
                    {
                        "metric_id": line.metric_id,
                        "scope": line.scope,
                        "delta_cents": delta,
                        "rule_id": line.rule_id,
                        "rule_note": line.rule_note,
                    }
                )
            else:
                entry["state"] = "unexplained"
                unexplained.append(
                    {
                        "metric_id": line.metric_id,
                        "scope": line.scope,
                        "delta_cents": delta,
                        "reason": "待核查：差额原因未经证实，不作推测",
                    }
                )
            present.append(delta)
        lines_out.append(entry)

    delta_cents = sum(present) if present else None

    # —— 统计贡献（不作因果解释）——
    by_scope = [
        {
            "scope": l["scope"],
            "delta_cents": l["delta_cents"],
            "share": (l["delta_cents"] / delta_cents) if delta_cents else None,
            "tag": "fact",
        }
        for l in lines_out
        if l["scope"] != "all" and l["delta_cents"] is not None and l["state"] != "zero"
    ]
    contributions = {"kind": "statistical", "note": _CONTRIB_NOTE, "by_scope": by_scope}

    # —— 限制与对账级别 ——
    limitations: list[str] = []
    if any(l["state"] == "missing" for l in lines_out):
        limitations.append("存在缺失对照值 —— 缺失≠0，不补零，净差只覆盖可比对行")
    nonzero = [l for l in lines_out if l["state"] in ("explained", "unexplained")]
    if any(not l["document_ref"] for l in nonzero):
        level = "summary"
        limitations.append("无对应明细单据 —— 不声称单据级对账（摘要级）")
    else:
        level = "document" if nonzero else "summary"
    run_cutoff = str(getattr(primary_run, "data_cutoff", "") or "")
    if not run_cutoff:
        level = "limited"
        limitations.append("主侧水位未知 —— 对账限定为严格摘要级")
    elif run_cutoff != str(reference.batch):
        level = "limited"
        limitations.append(
            f"批次/水位不同（参考 {reference.batch} ≠ 运行 {run_cutoff}）"
            "—— 严格限制：不声称完整对账"
        )

    return {
        "comparable": True,
        "delta_cents": delta_cents,
        "lines": lines_out,
        "explained": explained,
        "unexplained": unexplained,
        "contributions": contributions,
        "reasons": [],
        "limitations": limitations,
        "level": level,
        "evidence": evidence,
    }


def build_marketing_topic(primary_run: Any, reference: ReferenceReport, ctx: Any) -> dict[str, Any]:
    """营销净收款专题：概览 → 可比性 → 统计贡献 → 差异核对 → 待核查假设。

    事实/推断/建议分开标；假设只标「待核查」，不下因果结论；
    无可靠成本数据 —— 不评估投入产出（不称 ROI）。
    """
    report = reconcile(primary_run, reference, ctx)
    totals = dict(getattr(primary_run, "totals", None) or {})
    facts = [
        {"tag": "fact", "text": f"{mid} = {value} 分（已发布 DM 受控运行）"}
        for mid, value in sorted(totals.items())
        if value is not None
    ]
    if report["comparable"] and report["delta_cents"] is not None:
        facts.append(
            {"tag": "fact", "text": f"对账净差 {report['delta_cents']} 分（主侧 − 参考对照）"}
        )
    hypotheses: list[dict[str, str]] = []
    for item in report["unexplained"]:
        hypotheses.append(
            {
                "tag": "inference",
                "text": (
                    f"待核查假设：{item['metric_id']}（{item['scope']}）存在未知差额 "
                    f"{item['delta_cents']} 分，成因未经证实。"
                ),
            }
        )
    if report["unexplained"]:
        hypotheses.append(
            {"tag": "suggestion", "text": "建议核对参考报表的批次与归属规则后再下结论。"}
        )
    if not report["comparable"]:
        hypotheses.append(
            {"tag": "suggestion", "text": "建议先对齐期间与口径版本再对账。"}
        )
    return {
        "overview": {
            "facts": facts,
            "period": dict(getattr(primary_run, "period_or_as_of", None) or {}),
            "versions": dict(getattr(primary_run, "metric_versions", None) or {}),
        },
        "comparability": {
            "comparable": report["comparable"],
            "reasons": report["reasons"],
        },
        "contributions": report["contributions"],
        "reconciliation": report,
        "hypotheses": hypotheses,
        "limitations": [*report["limitations"], "投入产出未评估：无可靠成本数据"],
    }
