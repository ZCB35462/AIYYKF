"""Period change hints (T08). v1 demo rule — not an industry standard.

Rule: D = B − C (base_cents − current_cents), require B > 0,
D ≥ 10000 cents AND 100×D ≥ 20×B → state "hit" (significant decline).

M0 C02：可比性由**服务端按事实重算**（recheck_comparability），
不接受客户端传来的「可比」结论标志；基期区间由服务端按 period_mode 推导：

- `natural_month`：完整自然月对比 —— 2026-02-01~2026-03-01 的基期是
  **2026-01 整月**（2026-01-01~2026-02-01），**不是「本期减 30 天」**
  （2026-01-02~2026-02-01）。
- `equal_length`：与本期等长、紧邻之前的窗口（本期 28 天 → 基期
  2026-01-04~2026-02-01）。

混合单位/币种**显式拒绝**（ComparabilityError）；基期为零增长率是 None（null），
跨口径版本**不出裸差值**；用户选「按新口径/旧口径重算」而未实现时**明确返回不支持**。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Mapping

PERIOD_MODES: tuple[str, ...] = ("natural_month", "equal_length")


class ComparabilityError(ValueError):
    """服务端核验的显式拒绝（混合单位/币种、非法期间等）—— API 映射 400。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def _next_month_start(d: date) -> date:
    return date(d.year + (1 if d.month == 12 else 0), 1 if d.month == 12 else d.month + 1, 1)


@dataclass(frozen=True)
class PeriodSpan:
    """左闭右开区间 [start, end)。"""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ComparabilityError(
                "INVALID_PERIOD",
                f"期间区间无效（end 必须晚于 start）：{self.start} ~ {self.end}",
            )

    @classmethod
    def from_dict(cls, period: Mapping[str, Any] | None) -> "PeriodSpan | None":
        if period is None:
            return None
        try:
            start = date.fromisoformat(str(period.get("start") or "").strip())
            end = date.fromisoformat(str(period.get("end") or "").strip())
        except ValueError as exc:
            raise ComparabilityError(
                "INVALID_PERIOD", f"期间必须是 YYYY-MM-DD：{dict(period)!r}"
            ) from exc
        return cls(start, end)

    def as_dict(self) -> dict[str, str]:
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}

    @property
    def days(self) -> int:
        return (self.end - self.start).days

    @property
    def is_complete_natural_month(self) -> bool:
        """完整自然月：1 号到下月 1 号（左闭右开）。"""
        return self.start.day == 1 and _next_month_start(self.start) == self.end

    @property
    def previous_natural_month(self) -> "PeriodSpan":
        """本期之前的那个完整自然月。"""
        return PeriodSpan(_month_start(self.start - timedelta(days=1)), self.start)

    @property
    def previous_equal_length(self) -> "PeriodSpan":
        """紧邻本期之前、与本期等长的窗口。"""
        return PeriodSpan(self.start - timedelta(days=self.days), self.start)


def resolve_base_period(current: PeriodSpan, period_mode: str) -> PeriodSpan:
    """**服务端**推导基期区间 —— 前端不得自行「上一期减 30 天」。

    natural_month → 本期之前的完整自然月；equal_length → 等长窗口。
    未知模式或本期不符合模式要求时抛 ComparabilityError。
    """
    if period_mode == "natural_month":
        if not current.is_complete_natural_month:
            raise ComparabilityError(
                "NOT_NATURAL_MONTH",
                f"natural_month 模式的本期必须是完整自然月：{current.as_dict()}",
            )
        return current.previous_natural_month
    if period_mode == "equal_length":
        return current.previous_equal_length
    raise ComparabilityError(
        "INVALID_PERIOD_MODE",
        f"未知 period_mode={period_mode!r}，只支持 {PERIOD_MODES}",
    )


@dataclass(frozen=True)
class SideFacts:
    """一期的**结构化事实**（不是「可比」结论）—— 服务端据此重算可比性。"""

    cents: int | None = None
    period: PeriodSpan | None = None
    metric_ids: tuple[str, ...] = ()
    group_by: tuple[str, ...] = ()
    filters: tuple[Any, ...] = ()
    as_of: str = ""
    version: str = ""
    unit: str = ""
    currency: str = ""


@dataclass(frozen=True)
class Comparability:
    same_scope: bool
    same_metric: bool
    same_snapshot: bool
    complete_periods: bool
    quality_ok: bool
    # T32: 第 6 门 —— 两期是不是同一版口径。
    # 跨版本对比默认 not_applicable，并附 DriftWarning。
    same_metric_version: bool = True
    # M0 C02：基期语义、实际使用的两期区间与可比理由（服务端重算结论）。
    period_mode: str = ""
    base_period: PeriodSpan | None = None
    current_period: PeriodSpan | None = None
    reason: str = ""

    @property
    def ready(self) -> bool:
        return (
            self.same_scope
            and self.same_metric
            and self.same_snapshot
            and self.complete_periods
            and self.quality_ok
            and self.same_metric_version
        )

    @property
    def gates(self) -> tuple[str, ...]:
        """The six comparability gates — handy for the answer card."""
        return (
            "same_scope",
            "same_metric",
            "same_snapshot",
            "complete_periods",
            "quality_ok",
            "same_metric_version",
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "same_scope": self.same_scope,
            "same_metric": self.same_metric,
            "same_snapshot": self.same_snapshot,
            "complete_periods": self.complete_periods,
            "quality_ok": self.quality_ok,
            "same_metric_version": self.same_metric_version,
            "ready": self.ready,
            "period_mode": self.period_mode,
            "base_period": self.base_period.as_dict() if self.base_period else None,
            "current_period": self.current_period.as_dict() if self.current_period else None,
            "reason": self.reason,
        }


def complete_comparison() -> Comparability:
    """Test helper: fully comparable two-period inputs."""
    return Comparability(
        same_scope=True,
        same_metric=True,
        same_snapshot=True,
        complete_periods=True,
        quality_ok=True,
    )


_GATE_LABELS: dict[str, str] = {
    "same_scope": "同口径范围（指标/分组/过滤）",
    "same_metric": "同指标同度量（单位与币种）",
    "same_snapshot": "同时点快照",
    "complete_periods": "期间完整",
    "quality_ok": "输入金额质量",
    "same_metric_version": "同口径版本",
}


def _well_formed_cents(cents: int | None) -> bool:
    return isinstance(cents, int) and not isinstance(cents, bool)


def recheck_comparability(
    period_mode: str,
    base: SideFacts,
    current: SideFacts,
) -> Comparability:
    """**服务端重算**可比性 —— 不读取、不信任任何客户端「可比」标志。

    - 基期缺省时按 period_mode 从本期推导（natural_month → 前一完整自然月，
      绝不是「本期减 30 天」）；本期缺省则 fail-closed 不可比。
    - 期间不符模式形状（如 natural_month 下的 30 天伪基期）→ complete_periods=False。
    - 混合单位/币种 → 显式拒绝（ComparabilityError，调用方返回 400）。
    """
    if period_mode not in PERIOD_MODES:
        raise ComparabilityError(
            "INVALID_PERIOD_MODE",
            f"未知 period_mode={period_mode!r}，只支持 {PERIOD_MODES}",
        )
    if base.unit and current.unit and base.unit != current.unit:
        raise ComparabilityError(
            "MIXED_UNITS",
            f"两期单位不同（{base.unit} ≠ {current.unit}），拒绝比较",
        )
    if base.currency and current.currency and base.currency != current.currency:
        raise ComparabilityError(
            "MIXED_CURRENCY",
            f"两期币种不同（{base.currency} ≠ {current.currency}），拒绝比较",
        )

    derived: PeriodSpan | None = None
    period_issue = ""
    current_period = current.period
    base_period = base.period
    if current_period is not None:
        try:
            derived = resolve_base_period(current_period, period_mode)
        except ComparabilityError as exc:
            derived = None
            period_issue = exc.message
        if base_period is None:
            base_period = derived

    spans_ready = base_period is not None and current_period is not None
    shape_ok = False
    if spans_ready:
        if period_mode == "natural_month":
            shape_ok = (
                base_period.is_complete_natural_month
                and current_period.is_complete_natural_month
            )
            if not shape_ok and derived is not None:
                period_issue = (
                    f"natural_month 要求完整自然月：基期 "
                    f"{base_period.start}~{base_period.end} 不是完整自然月"
                    f"（应为 {derived.start}~{derived.end}）"
                )
        else:
            shape_ok = base_period.days == current_period.days
            if not shape_ok and derived is not None:
                period_issue = (
                    f"equal_length 要求两期等长：基期 {base_period.days} 天、"
                    f"本期 {current_period.days} 天（等长基期应为 "
                    f"{derived.start}~{derived.end}）"
                )
    elif not period_issue:
        period_issue = "缺少基期/本期区间，服务端无法核验期间完整性"

    same_metric = (
        bool(base.metric_ids)
        and tuple(base.metric_ids) == tuple(current.metric_ids)
        and bool(base.unit and current.unit and base.unit == current.unit)
        and bool(
            base.currency
            and current.currency
            and base.currency == current.currency
        )
    )
    same_scope = (
        bool(base.metric_ids)
        and tuple(base.metric_ids) == tuple(current.metric_ids)
        and tuple(base.group_by) == tuple(current.group_by)
        and list(base.filters) == list(current.filters)
    )
    same_snapshot = base.as_of == current.as_of
    quality_ok = _well_formed_cents(base.cents) and _well_formed_cents(current.cents)
    same_metric_version = bool(base.version) and base.version == current.version

    gates = {
        "same_scope": same_scope,
        "same_metric": same_metric,
        "same_snapshot": same_snapshot,
        "complete_periods": spans_ready and shape_ok,
        "quality_ok": quality_ok,
        "same_metric_version": same_metric_version,
    }
    failed = [name for name in (
        "same_scope",
        "same_metric",
        "same_snapshot",
        "complete_periods",
        "quality_ok",
        "same_metric_version",
    ) if not gates[name]]

    if not failed:
        if period_mode == "natural_month":
            span_note = (
                f"基期 {base_period.start}~{base_period.end} 为完整自然月"
                + ("（服务端推导）" if base.period is None else "")
            )
        else:
            span_note = (
                f"基期 {base_period.start}~{base_period.end} 与本期等长"
                f"（{current_period.days} 天）"
                + ("（服务端推导）" if base.period is None else "")
            )
        reason = (
            f"服务端重算可比（period_mode={period_mode}）：{span_note}；"
            f"两期同指标、同口径版本 {base.version}、同单位 {base.unit}、同币种 {base.currency}"
        )
    else:
        reason = "不可比（服务端重算）：" + "；".join(
            f"{_GATE_LABELS[name]}不满足" for name in failed
        )
        if not gates["complete_periods"] and period_issue:
            reason += f"；{period_issue}"

    return Comparability(
        same_scope=same_scope,
        same_metric=same_metric,
        same_snapshot=same_snapshot,
        complete_periods=gates["complete_periods"],
        quality_ok=quality_ok,
        same_metric_version=same_metric_version,
        period_mode=period_mode,
        base_period=base_period,
        current_period=current_period,
        reason=reason,
    )


# --- remedy（口径漂移的三条出路） ------------------------------------------

REMEDY_SUPPORT: dict[str, tuple[bool, str]] = {
    "recompute_new": (
        False,
        "按新口径重算历史当前未实现（M0），明确不支持；不返回伪造的重算值",
    ),
    "recompute_old": (
        False,
        "按旧口径重算当期当前未实现（M0），明确不支持；不返回伪造的重算值",
    ),
    "annotate": (
        True,
        "分别标注口径版本后并列展示（对比结果携带 base/current 版本与值）",
    ),
}


def remedy_status(action: str) -> dict[str, Any]:
    """处理选择的实现状态 —— **未实现的选择明确返回不支持，不是假按钮**。"""
    if action not in REMEDY_SUPPORT:
        raise ComparabilityError(
            "INVALID_REMEDY", f"未知处理选择：{action!r}，只支持 {tuple(REMEDY_SUPPORT)}"
        )
    supported, reason = REMEDY_SUPPORT[action]
    return {"action": action, "supported": supported, "reason": reason}


@dataclass(frozen=True)
class ChangeHint:
    state: str  # hit | not_hit | not_applicable
    base_cents: int | None
    current_cents: int | None
    delta_cents: int | None
    rule: str = "D=B-C, B>0, D>=10000 and 100*D>=20*B (v1 demo)"
    reason: str = ""
    # M0 C02：增长率 —— 基期为零（或不可比）→ None（null），绝不算假增长率。
    growth_rate: float | None = None
    period_mode: str = ""
    base_period: dict[str, str] | None = None
    current_period: dict[str, str] | None = None
    comparability: Comparability | None = None
    remedy_action: str = ""
    remedy_supported: bool | None = None
    remedy_reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "base_cents": self.base_cents,
            "current_cents": self.current_cents,
            "delta_cents": self.delta_cents,
            "rule": self.rule,
            "reason": self.reason,
            "growth_rate": self.growth_rate,
            "period_mode": self.period_mode,
            "base_period": self.base_period,
            "current_period": self.current_period,
            "comparability": self.comparability.as_dict() if self.comparability else None,
            "remedy_action": self.remedy_action,
            "remedy_supported": self.remedy_supported,
            "remedy_reason": self.remedy_reason,
        }


def evaluate_change(
    base_cents: int | None,
    current_cents: int | None,
    comparability: Comparability,
    *,
    remedy: str = "",
) -> ChangeHint:
    base_period = comparability.base_period.as_dict() if comparability.base_period else None
    current_period = (
        comparability.current_period.as_dict() if comparability.current_period else None
    )

    def _hint(
        state: str,
        delta: int | None,
        reason: str,
        *,
        growth_rate: float | None = None,
        remedy_supported: bool | None = None,
        remedy_reason: str = "",
    ) -> ChangeHint:
        return ChangeHint(
            state=state,
            base_cents=base_cents,
            current_cents=current_cents,
            delta_cents=delta,
            reason=reason,
            growth_rate=growth_rate,
            period_mode=comparability.period_mode,
            base_period=base_period,
            current_period=current_period,
            comparability=comparability,
            remedy_action=remedy,
            remedy_supported=remedy_supported,
            remedy_reason=remedy_reason,
        )

    remedy_info = remedy_status(remedy) if remedy else None
    if remedy_info is not None and not remedy_info["supported"]:
        # 用户选了未实现的处理方式 → 明确不支持，绝不返回假结果。
        return _hint(
            "not_applicable",
            None,
            remedy_info["reason"],
            remedy_supported=False,
            remedy_reason=remedy_info["reason"],
        )

    if base_cents is None or current_cents is None:
        return _hint(
            "not_applicable",
            None,
            "缺少基期或本期金额",
            remedy_supported=remedy_info["supported"] if remedy_info else None,
            remedy_reason=remedy_info["reason"] if remedy_info else "",
        )
    if not isinstance(base_cents, int) or not isinstance(current_cents, int):
        return _hint(
            "not_applicable",
            None,
            "金额必须为整数分",
            remedy_supported=remedy_info["supported"] if remedy_info else None,
            remedy_reason=remedy_info["reason"] if remedy_info else "",
        )
    if not comparability.ready:
        reason = "比较条件不完整或质量未通过"
        if not comparability.same_metric_version:
            # 跨口径版本：**不出裸差值**
            reason = "两期口径版本不同，不出裸差值"
        if comparability.reason:
            reason = f"{reason}：{comparability.reason}"
        return _hint(
            "not_applicable",
            None,
            reason,
            remedy_supported=remedy_info["supported"] if remedy_info else None,
            remedy_reason=remedy_info["reason"] if remedy_info else "",
        )
    if base_cents <= 0:
        # 基期为零/负：增长率是 null（除零无意义），不是 0。
        return _hint(
            "not_applicable",
            None,
            "基期非正，不适用变化提示",
            remedy_supported=remedy_info["supported"] if remedy_info else None,
            remedy_reason=remedy_info["reason"] if remedy_info else "",
        )

    delta = base_cents - current_cents
    hit = delta >= 10000 and (100 * delta) >= (20 * base_cents)
    return _hint(
        "hit" if hit else "not_hit",
        delta,
        "显著下降" if hit else "未达显著下降阈值",
        growth_rate=(current_cents - base_cents) / base_cents,
        remedy_supported=remedy_info["supported"] if remedy_info else None,
        remedy_reason=remedy_info["reason"] if remedy_info else "",
    )
