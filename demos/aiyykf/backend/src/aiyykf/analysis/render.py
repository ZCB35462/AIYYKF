"""T08 render: KPI/table/chart facts bound to result refs; model cannot invent numbers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..core.contracts import RequestContext
from ..core.identity import AccessDenied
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
    value_cents: int
    label: str = ""
    dims: dict[str, Any] = field(default_factory=dict)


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


def render_analysis(
    result_facts: list[ResultFact],
    model_claims: list[ModelClaim],
    ctx: RequestContext,
    *,
    comparability: Comparability | None = None,
    base_fact: ResultFact | None = None,
    current_fact: ResultFact | None = None,
) -> AnalysisResultView:
    """Backend owns all amounts/charts. Model text is filtered to bound claims."""
    if "run_analysis" not in ctx.identity.capabilities:
        raise AccessDenied("ACCESS_DENIED", "缺少分析能力")

    allowed = {f.result_id for f in result_facts}
    for c in model_claims:
        for r in c.result_refs:
            if r not in allowed:
                raise RenderError("UNKNOWN_RESULT_REF", f"未知结果引用: {r}")

    # 计数型指标（2026-10-24）：存的是个数不是分，不得 ÷100 当金额展示
    _COUNT_UNITS = {"M04": "单", "M05": "人"}
    kpis = [
        {
            "metric_id": f.metric_id,
            "label": f.label or f.metric_id,
            "value_cents": int(f.value_cents),
            "value_display": (
                f"{int(f.value_cents)}{_COUNT_UNITS[f.metric_id]}"
                if f.metric_id in _COUNT_UNITS
                else f"{f.value_cents / 100:.2f}元"
            ),
            "result_id": f.result_id,
        }
        for f in result_facts
    ]
    table_rows = [
        {
            "metric_id": f.metric_id,
            "value_cents": int(f.value_cents),
            **{k: v for k, v in f.dims.items()},
        }
        for f in result_facts
    ]

    chart = {
        "type": "bar" if len(result_facts) > 1 else "kpi",
        "categories": [f.metric_id for f in result_facts],
        "series": [
            {
                "name": "value_cents",
                "data": [int(f.value_cents) for f in result_facts],
            }
        ],
        "unit": "cent",
        "display_unit": "yuan",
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
        {f.value_cents / 100.0 for f in result_facts},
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
