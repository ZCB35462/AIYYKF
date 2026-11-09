"""T08 render: KPI/table/chart facts bound to result refs; model cannot invent numbers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from ..core.contracts import RequestContext
from ..core.identity import AccessDenied
from .catalog import UNKNOWN_UNIT, MetricCatalog, UnitSpec, normalize_unit
from .comparison import Comparability, ChangeHint, evaluate_change


class RenderError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass
class ResultFact:
    result_id: str
    metric_id: str
    # 金额是整数分；None = 比值分母为零等“不适用”（undefined），与 0 区分
    value_cents: int | None
    label: str = ""
    dims: dict[str, Any] = field(default_factory=dict)
    # M0-C03：可选单位投影；目录查不到该指标时兜底。旧调用不带也兼容。
    unit: str | None = None


@dataclass
class ModelClaim:
    """Model text can cite result refs + claim kind. Never free-form amounts."""

    kind: str  # explain | compare | next_step | caution
    text: str = ""
    result_refs: tuple[str, ...] = ()
    metric_ids: tuple[str, ...] = ()


@dataclass
class AnalysisResultView:
    kpis: list[dict[str, Any]]
    table_rows: list[dict[str, Any]]
    chart: dict[str, Any]
    change_hint: dict[str, Any] | None
    evidence: dict[str, Any]
    display_notes: list[str]
    model_text_safe: list[str]
    requires_manual_review: bool = False


_CAUSAL = re.compile(r"(因为|由于|导致|原因在于|根本原因|因此|所以)")
_MONEY = re.compile(r"\d+(?:\.\d+)?\s*(?:元|万元|亿元)")


def _sanitize_claim_text(text: str, allowed_amounts_yuan: set[float]) -> tuple[str, bool]:
    """Strip unsupported causality and money figures not matching bound facts."""
    flagged = False
    if _CAUSAL.search(text):
        text = _CAUSAL.sub("[因果待核验]", text)
        flagged = True

    def _money_sub(m: re.Match[str]) -> str:
        nonlocal flagged
        num = float(re.match(r"[\d.]+", m.group(0)).group())
        if any(abs(num - a) < 0.011 for a in allowed_amounts_yuan):
            return m.group(0)
        flagged = True
        return "[金额待核验]"

    text = _MONEY.sub(_money_sub, text)
    return text, flagged


def _filter_claims(
    claims: list[ModelClaim],
    allowed_result_ids: set[str],
    allowed_amounts_yuan: set[float],
) -> tuple[list[str], list[str]]:
    """Keep only claims bound to known results; scrub unsupported numbers/causality."""
    safe: list[str] = []
    notes: list[str] = []
    for c in claims:
        if not c.result_refs:
            notes.append("模型表述未绑定 result 引用，已不展示")
            continue
        text = (c.text or "").strip()
        if not text:
            continue
        cleaned, flagged = _sanitize_claim_text(text, allowed_amounts_yuan)
        if flagged:
            notes.append("模型表述含未支持金额或因果断言，已标注待核验")
        safe.append(cleaned)
    return safe, notes


@lru_cache(maxsize=1)
def _default_catalog() -> MetricCatalog | None:
    """旧调用不带 catalog 时，从打包指标目录投影单位。"""
    try:
        from ..core.assets import catalog_path
        from .catalog import load_catalog

        return load_catalog(catalog_path())
    except Exception:  # pragma: no cover - 目录不可用时按缺单位处理
        return None


def _unit_spec_for(
    metric_id: str, catalog: MetricCatalog | None, unit: str | None
) -> UnitSpec:
    """单位从 catalog.unit 投影；目录查不到该指标时用事实自带 unit 兜底。"""
    spec = catalog.unit_of(metric_id) if catalog is not None else UNKNOWN_UNIT
    if spec.known:
        return spec
    return normalize_unit(unit)


def format_metric_value(
    metric_id: str,
    value: int | None,
    catalog: MetricCatalog | None,
    *,
    unit: str | None = None,
) -> dict[str, Any]:
    """把结果值投影成单位/倍率/规范展示（M0-C03）。

    - 计算链保持存储原值（金额整数分），只有展示层按 display_divisor 换算；
    - value=None 表示比值分母为零等“不适用”：undefined/null，不是 0；
    - catalog 缺明确单位时明确 unknown，不冒充金额。
    """
    spec = _unit_spec_for(metric_id, catalog, unit)
    entry: dict[str, Any] = {
        "metric_id": metric_id,
        "value": value,
        "unit": spec.raw if spec.known else "unknown",
        "unit_kind": spec.kind,
        "display_unit": spec.display or None,
        "display_divisor": spec.display_divisor,
    }
    if value is None:
        entry["value_display"] = None
        entry["display_state"] = "undefined"
        return entry
    if not spec.known:
        entry["value_display"] = f"{value}（单位未知）"
        entry["display_state"] = "unknown_unit"
        return entry
    if spec.kind == "money":
        entry["value_display"] = f"{value / spec.display_divisor:.2f}{spec.display}"
    else:
        entry["value_display"] = f"{int(value)}{spec.display}"
    entry["display_state"] = "ok"
    return entry


def _unit_projection(
    metric_id: str,
    value: int | None,
    catalog: MetricCatalog | None,
    unit: str | None,
) -> dict[str, Any]:
    """KPI/表共用的单位元数据（不含重复的 value/metric_id 键）。"""
    entry = format_metric_value(metric_id, value, catalog, unit=unit)
    entry.pop("metric_id", None)
    entry.pop("value", None)
    return entry


def render_analysis(
    result_facts: list[ResultFact],
    model_claims: list[ModelClaim],
    ctx: RequestContext,
    *,
    comparability: Comparability | None = None,
    base_fact: ResultFact | None = None,
    current_fact: ResultFact | None = None,
    catalog: MetricCatalog | None = None,
) -> AnalysisResultView:
    """Backend owns all amounts/charts. Model text is filtered to bound claims."""
    if "run_analysis" not in ctx.identity.capabilities:
        raise AccessDenied("ACCESS_DENIED", "缺少分析能力")

    allowed = {f.result_id for f in result_facts}
    for c in model_claims:
        for r in c.result_refs:
            if r not in allowed:
                raise RenderError("UNKNOWN_RESULT_REF", f"未知结果引用: {r}")

    # M0-C03：单位/倍率从 catalog.unit 投影（金额是分不是元，件数/人数不得 ÷100）；
    # 目录缺明确单位时明确 unknown，不冒充金额
    cat = catalog if catalog is not None else _default_catalog()
    kpis = [
        {
            "metric_id": f.metric_id,
            "label": f.label or f.metric_id,
            "value_cents": f.value_cents,
            "result_id": f.result_id,
            **_unit_projection(f.metric_id, f.value_cents, cat, f.unit),
        }
        for f in result_facts
    ]
    table_rows = [
        {
            "metric_id": f.metric_id,
            "value_cents": f.value_cents,
            **_unit_projection(f.metric_id, f.value_cents, cat, f.unit),
            **{k: v for k, v in f.dims.items()},
        }
        for f in result_facts
    ]

    specs = [_unit_spec_for(f.metric_id, cat, f.unit) for f in result_facts]
    unit_keys = {(s.raw if s.known else "unknown") for s in specs}
    if len(unit_keys) == 1:
        only = specs[0]
        if not only.known:
            chart_unit: str | None = "unknown"
            chart_display: str | None = None
            axis_policy = "unknown_unit"
        else:
            # 金额：存储整数分、展示元 —— 沿用前端 cent/yuan 换算契约
            chart_unit = "cent" if only.kind == "money" and only.display_divisor == 100 else only.raw
            chart_display = "yuan" if only.kind == "money" else only.display
            axis_policy = "single_unit"
    else:
        # 混合单位不混同一数值轴（C03/Review Focus #3）
        chart_unit, chart_display, axis_policy = "mixed", None, "mixed_units_no_shared_axis"

    chart = {
        "type": "bar" if len(result_facts) > 1 else "kpi",
        "categories": [f.metric_id for f in result_facts],
        "series": [
            {
                "name": "value_cents",
                # 计算链保持整数分；undefined（None）与 0 区分
                "data": [
                    int(f.value_cents) if f.value_cents is not None else None
                    for f in result_facts
                ],
            }
        ],
        "unit": chart_unit,
        "display_unit": chart_display,
        "axis_policy": axis_policy,
    }

    change_payload = None
    if base_fact is not None and current_fact is not None:
        if base_fact.result_id not in allowed or current_fact.result_id not in allowed:
            raise RenderError(
                "UNKNOWN_RESULT_REF", "比较基期/本期必须来自已绑定 result"
            )
        if comparability is None:
            raise RenderError(
                "COMPARABILITY_REQUIRED",
                "必须显式提供 comparability，不得默认视为可比",
            )
        if base_fact.value_cents is None or current_fact.value_cents is None:
            # 比值分母为零 = undefined，不是 0，不参与差值（不遮错）
            raise RenderError(
                "UNDEFINED_VALUE",
                "比值分母为零（undefined）的期间不参与差值比较",
            )
        hint: ChangeHint = evaluate_change(
            base_fact.value_cents, current_fact.value_cents, comparability
        )
        change_payload = {
            "state": hint.state,
            "base_cents": hint.base_cents,
            "current_cents": hint.current_cents,
            "delta_cents": hint.delta_cents,
            "rule": hint.rule,
            "reason": hint.reason,
        }

    safe_text, notes = _filter_claims(
        model_claims,
        allowed,
        {f.value_cents / 100.0 for f in result_facts if f.value_cents is not None},
    )

    evidence = {
        "metric_definitions": {f.metric_id: f.label or f.metric_id for f in result_facts},
        "period_or_as_of": "bound by result_id",
        "data_cutoff": "bound by result_id",
        "filters": "bound by result_id",
        "auth_scopes": sorted(ctx.identity.data_scopes),
        "result_ids": sorted(allowed),
        "note": "业务视图不含 SQL；数值仅来自 result 引用绑定",
    }

    return AnalysisResultView(
        kpis=kpis,
        table_rows=table_rows,
        chart=chart,
        change_hint=change_payload,
        evidence=evidence,
        display_notes=notes,
        model_text_safe=safe_text,
        requires_manual_review=bool(notes),
    )


EXPORT_FIELDS = frozenset({"kpis", "table_rows", "change_hint", "evidence", "contains_sql"})


def build_export_payload(
    view: AnalysisResultView,
    ctx: RequestContext,
    *,
    max_rows: int = 500,
) -> dict[str, Any]:
    """Export authorized summary only: field allowlist + row cap + capability."""
    if "run_analysis" not in ctx.identity.capabilities:
        raise AccessDenied("ACCESS_DENIED", "无权导出")
    if len(view.table_rows) > max_rows:
        raise RenderError(
            "ROW_LIMIT",
            f"导出行数 {len(view.table_rows)} 超过上限 {max_rows}",
        )
    payload = {
        "kpis": view.kpis,
        "table_rows": view.table_rows,
        "change_hint": view.change_hint,
        "evidence": view.evidence,
        "contains_sql": False,
    }
    extra = set(payload) - EXPORT_FIELDS
    if extra:
        raise RenderError("EXPORT_FIELD", f"非法导出字段: {sorted(extra)}")
    return payload
