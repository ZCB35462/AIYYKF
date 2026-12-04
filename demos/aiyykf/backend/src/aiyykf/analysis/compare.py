"""跨期对比与单据下钻（T36）。

**这两个工具是 02 计划承诺过、但一直没实现的旧账。**

### `compare_periods` —— 跨版本对比的正确载体

当口径在两期之间变更过（2026-04-01 改了一次口径），
「今年 vs 去年」这两个数**是在不同定义下算出来的** —— 差值没有意义。

**这种失败模式很安静**：系统返回两个看着都合理的数，
用户把差值读成业务信号。在 BI 里这是**最贵的一种错**。

所以这里的规则是：**版本不一致就不给结论**，
而是给出 `DriftWarning` + 三条出路（按新口径重算 / 按旧口径重算 / 分别标注并列）。

**替用户选不是这个模块的事，警告才是。**

### `get_records` —— 让 `record_refs` 真正能下钻

`AnalysisResult.record_refs` 早就在契约里声明了，但**从来没有填充路径** ——
也就是说那个下钻入口一直是死的。

这个工具把它接上：按授权字段投影出单据摘要，
**越权字段一律不返回**（不是过滤后返回，是根本不查）。

"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.contracts import AnalysisResult, RequestContext
from ..core.identity import authorize
from .catalog import MetricCatalog
from .comparison import (
    PERIOD_MODES,
    ComparabilityError,
    PeriodSpan,
    remedy_status,
    resolve_base_period,
)
from .drift import DriftWarning
from .executor import ExecutionError, query_metrics


COMPARE_PERIODS_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "base_period": {
            "type": "object",
            "description": (
                "基期，键为 start/end/tz 的对象；左闭右开区间 [start, end)，"
                "查询某月 end 写下个月 1 号。缺省时由服务端按 period_mode 推导"
                "（natural_month → 本期之前完整自然月，绝不是「上一期减 30 天」；"
                "equal_length → 紧邻本期之前的等长窗口）"
            ),
        },
        "current_period": {
            "type": "object",
            "description": "本期，键为 start/end/tz 的对象；与基期同口径同粒度",
        },
        "period_mode": {
            "type": "string",
            "enum": ["natural_month", "equal_length"],
            "description": (
                "基期语义：natural_month=完整自然月对比（默认，2 月对比 1 月整月）；"
                "equal_length=与本期等长的窗口对比"
            ),
        },
        "remedy": {
            "type": "string",
            "enum": ["recompute_new", "recompute_old", "annotate"],
            "description": (
                "口径漂移的处理选择；recompute_* 当前未实现，"
                "会明确返回不支持且不给裸差值"
            ),
        },
        "metric_ids": {
            "type": "array",
            "description": "要对比的指标 ID 列表，如 M01 / M03",
        },
        "group_by": {
            "type": "array",
            "description": "分组维度列表，如 region；两期必须一致",
        },
        "filters": {
            "type": "array",
            "description": "过滤条件数组，元素含 field/op/value；两期必须一致",
        },
    },
    "required": ["current_period", "metric_ids"],
}

GET_RECORDS_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "result_id": {
            "type": "string",
            "description": "已完成的 query_metrics 结果 ID（res- 前缀）",
        },
        "limit": {
            "type": "integer",
            "description": "返回条数上限 1..100，默认 20",
        },
        "cursor": {
            "type": "string",
            "description": "翻页游标，取自上一次响应的 next_cursor；首页省略",
        },
    },
    "required": ["result_id"],
}


@dataclass(frozen=True)
class PeriodComparison:
    """一条指标在两期之间的对比。"""

    metric_id: str
    metric_name: str
    base_value: int | None
    current_value: int | None
    base_version: str = ""
    current_version: str = ""
    comparable: bool = True
    blocked_reason: str = ""

    @property
    def delta(self) -> int | None:
        """差值。**版本不一致时为 None** —— 不给一个没有意义的差。"""
        if not self.comparable:
            return None
        if self.base_value is None or self.current_value is None:
            return None
        return self.current_value - self.base_value

    @property
    def ratio(self) -> float | None:
        """比值。基期为 0 时**不返回**（除零没有意义）。"""
        if not self.comparable:
            return None
        if self.base_value is None or self.current_value is None:
            return None
        if self.base_value == 0:
            return None
        return self.current_value / self.base_value

    @property
    def growth_rate(self) -> float | None:
        """增长率 (current − base) / base。

        **基期为 0 → None（null）**，不可比/缺值也 None —— 不算假增长率。
        """
        if not self.comparable:
            return None
        if self.base_value is None or self.current_value is None:
            return None
        if self.base_value == 0:
            return None
        return (self.current_value - self.base_value) / self.base_value

    def as_dict(self) -> dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "metric_name": self.metric_name,
            "base_value": self.base_value,
            "current_value": self.current_value,
            "base_version": self.base_version,
            "current_version": self.current_version,
            "comparable": self.comparable,
            "blocked_reason": self.blocked_reason,
            "delta": self.delta,
            "ratio": self.ratio,
            "growth_rate": self.growth_rate,
        }


@dataclass(frozen=True)
class ComparisonResult:
    """两期对比的完整结果。"""

    base_result_id: str
    current_result_id: str
    comparisons: tuple[PeriodComparison, ...] = ()
    drift_warnings: tuple[DriftWarning, ...] = ()
    comparable: bool = True
    blocked_reason: str = ""
    # M0 C02：基期语义、服务端实际使用的两期区间与可比理由。
    period_mode: str = ""
    base_period: dict[str, str] | None = None
    current_period: dict[str, str] | None = None
    comparability_reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "base_result_id": self.base_result_id,
            "current_result_id": self.current_result_id,
            "comparable": self.comparable,
            "blocked_reason": self.blocked_reason,
            "period_mode": self.period_mode,
            "base_period": self.base_period,
            "current_period": self.current_period,
            "comparability_reason": self.comparability_reason,
            "comparisons": [c.as_dict() for c in self.comparisons],
            "drift_warnings": [w.summary() for w in self.drift_warnings],
        }


def totals_by_metric(result: AnalysisResult) -> dict[str, int]:
    """Pull the per-metric totals out of a result, in a stable order."""
    out: dict[str, int] = {}
    for key, value in (result.totals or {}).items():
        if isinstance(value, dict):
            for sub, v in value.items():
                if isinstance(v, (int, float)):
                    out[f"{key}.{sub}"] = int(v)
        elif isinstance(value, (int, float)):
            out[key] = int(value)
    return out


def metric_key_for(total_key: str, metric_ids: Sequence[str]) -> str | None:
    """Map a totals key back to the metric id it belongs to."""
    for mid in metric_ids:
        if total_key == mid or total_key.startswith(mid + "."):
            return mid
    return None


def _period_span(period: dict[str, Any] | None) -> PeriodSpan | None:
    """Normalize a period dict into a PeriodSpan ([start, end) ISO dates)."""
    if not period:
        return None
    if not str(period.get("start") or "").strip() or not str(period.get("end") or "").strip():
        return None
    try:
        return PeriodSpan.from_dict(period)
    except ComparabilityError:
        return None


def _comparable_shape(
    base: dict[str, Any],
    current: dict[str, Any],
) -> str:
    """Two periods must be comparable in shape, not just in length."""
    if not base or not current:
        return "期间参数不完整"
    if len(base) != len(current):
        return "两期筛选条件数量不同，不可比"
    for key in ("group_by", "filters"):
        b = base.get(key) or []
        c = current.get(key) or []
        if list(b) != list(c):
            return f"两期的 {key} 不一致，不可比"
    return ""


def make_compare_periods_tool(
    *,
    ctx: RequestContext,
    database_path: Path,
    dataset_id: str,
    catalog: MetricCatalog | None = None,
    results: dict[str, AnalysisResult] | None = None,
) -> Callable[..., dict[str, Any]]:
    """compare_periods(base, current, metrics) → 差值/比值 + 口径漂移警告.

    **版本不一致就不给结论** —— 给 DriftWarning 和三条出路。
    替用户选不是工具的事。
    """
    if catalog is None:
        from .catalog import load_catalog
        from ..core.assets import catalog_path

        catalog = load_catalog(catalog_path())
    store: dict[str, AnalysisResult] = results if results is not None else {}

    def compare_periods(
        base_period: dict[str, Any] | None = None,
        current_period: dict[str, Any] | None = None,
        metric_ids: list[str] | None = None,
        group_by: list[str] | None = None,
        filters: list[dict[str, Any]] | None = None,
        period_mode: str = "natural_month",
        remedy: str | None = None,
    ) -> dict[str, Any]:
        authorize(ctx.identity, "run_analysis")

        shape_error = _comparable_shape(
            {"group_by": group_by or [], "filters": filters or []},
            {"group_by": group_by or [], "filters": filters or []},
        )
        if period_mode not in PERIOD_MODES:
            return {
                "ok": False,
                "code": "INVALID_PERIOD_MODE",
                "message": f"未知 period_mode={period_mode!r}，只支持 {PERIOD_MODES}",
            }
        current_span = _period_span(current_period)
        if current_span is None:
            return {
                "ok": False,
                "code": "INVALID_PERIOD",
                "message": "本期必须给出 start 与 end",
            }
        if not metric_ids:
            return {
                "ok": False,
                "code": "NO_METRICS",
                "message": "至少要给一个指标 ID",
            }
        # 基期缺省 → **服务端推导**（natural_month=前一完整自然月，
        # 绝不是「上一期减 30 天」；equal_length=等长窗口）。
        try:
            derived_span = resolve_base_period(current_span, period_mode)
        except ComparabilityError as exc:
            return {"ok": False, "code": exc.code, "message": exc.message}
        base_span = _period_span(base_period) if base_period else derived_span
        if base_span is None:
            return {
                "ok": False,
                "code": "INVALID_PERIOD",
                "message": "基期必须给出 start 与 end，或省略由服务端推导",
            }
        if period_mode == "natural_month" and not (
            base_span.is_complete_natural_month and current_span.is_complete_natural_month
        ):
            return {
                "ok": False,
                "code": "PERIOD_NOT_COMPARABLE",
                "message": (
                    f"natural_month 要求完整自然月：基期 "
                    f"{base_span.start}~{base_span.end}、本期 "
                    f"{current_span.start}~{current_span.end}"
                    f"（本期前一完整自然月应为 {derived_span.start}~{derived_span.end}）"
                ),
            }
        if period_mode == "equal_length" and base_span.days != current_span.days:
            return {
                "ok": False,
                "code": "PERIOD_NOT_COMPARABLE",
                "message": (
                    f"equal_length 要求两期等长：基期 {base_span.days} 天、"
                    f"本期 {current_span.days} 天（等长基期应为 "
                    f"{derived_span.start}~{derived_span.end}）"
                ),
            }
        if base_span == current_span:
            return {
                "ok": False,
                "code": "SAME_PERIOD",
                "message": "基期与当期是同一区间，不构成对比",
            }
        remedy_info: dict[str, Any] | None = None
        forced_block = ""
        if remedy:
            try:
                remedy_info = remedy_status(remedy)
            except ComparabilityError as exc:
                return {"ok": False, "code": exc.code, "message": exc.message}
            if not remedy_info["supported"]:
                # 用户选了未实现的重算 → 明确不支持，也绝不给裸差值。
                forced_block = remedy_info["reason"]

        def _run(span: PeriodSpan) -> AnalysisResult:
            spec = {
                "metric_ids": list(metric_ids),
                "period": {
                    "start": span.start.isoformat(),
                    "end": span.end.isoformat(),
                    "tz": (base_period or current_period or {}).get("tz") or "Asia/Shanghai",
                },
                "group_by": list(group_by or []),
                "filters": list(filters or []),
            }
            res = query_metrics(
                spec,
                ctx,
                database_path=database_path,
                dataset_id=dataset_id,
                catalog=catalog,
            )
            store[res.result_id] = res
            return res

        base_result = _run(base_span)
        current_result = _run(current_span)

        base_totals = totals_by_metric(base_result)
        current_totals = totals_by_metric(current_result)

        comparisons: list[PeriodComparison] = []
        warnings: list[DriftWarning] = []
        blocked_reason = ""

        for mid in metric_ids:
            base_value: int | None = None
            current_value: int | None = None
            for key, value in base_totals.items():
                if metric_key_for(key, [mid]) == mid:
                    base_value = value
                    break
            for key, value in current_totals.items():
                if metric_key_for(key, [mid]) == mid:
                    current_value = value
                    break

            base_version = (base_result.metric_versions or {}).get(mid, "")
            current_version = (current_result.metric_versions or {}).get(mid, "")
            versions_differ = bool(base_version) and bool(current_version) and (
                base_version != current_version
            )

            if versions_differ:
                warning = _drift_warning_for(
                    catalog, mid, base_version, current_version
                )
                warnings.append(warning)
                comparisons.append(
                    PeriodComparison(
                        metric_id=mid,
                        metric_name=_metric_name(catalog, mid),
                        base_value=base_value,
                        current_value=current_value,
                        base_version=base_version,
                        current_version=current_version,
                        comparable=False,
                        blocked_reason=(
                            f"两期口径版本不同（{base_version} → {current_version}），"
                            "差值无意义，需先处理口径漂移"
                        ),
                    )
                )
                if not blocked_reason:
                    blocked_reason = "存在口径版本不一致的指标"
            else:
                comparisons.append(
                    PeriodComparison(
                        metric_id=mid,
                        metric_name=_metric_name(catalog, mid),
                        base_value=base_value,
                        current_value=current_value,
                        base_version=base_version,
                        current_version=current_version,
                        comparable=not forced_block,
                        blocked_reason=forced_block,
                    )
                )

        if forced_block and not blocked_reason:
            blocked_reason = forced_block
        comparability_reason = _comparability_reason(
            period_mode=period_mode,
            base_span=base_span,
            current_span=current_span,
            derived=base_period is None,
            drift=bool(warnings),
            forced_block=forced_block,
        )
        result = ComparisonResult(
            base_result_id=base_result.result_id,
            current_result_id=current_result.result_id,
            comparisons=tuple(comparisons),
            drift_warnings=tuple(warnings),
            comparable=not warnings and not forced_block,
            blocked_reason=blocked_reason,
            period_mode=period_mode,
            base_period=base_span.as_dict(),
            current_period=current_span.as_dict(),
            comparability_reason=comparability_reason,
        )
        return {
            "ok": True,
            "tool_version": "compare_periods/1",
            "base_result_id": result.base_result_id,
            "current_result_id": result.current_result_id,
            "comparable": result.comparable,
            "blocked_reason": result.blocked_reason,
            "period_mode": result.period_mode,
            "base_period": result.base_period,
            "current_period": result.current_period,
            "comparability_reason": result.comparability_reason,
            "remedy": remedy_info,
            "comparisons": [c.as_dict() for c in result.comparisons],
            "drift_warnings": [w.summary() for w in result.drift_warnings],
            "record_refs": sorted(
                set(base_result.record_refs) | set(current_result.record_refs)
            ),
        }

    return compare_periods


def _comparability_reason(
    *,
    period_mode: str,
    base_span: PeriodSpan,
    current_span: PeriodSpan,
    derived: bool,
    drift: bool,
    forced_block: str,
) -> str:
    """可比理由（M0 C02）：写进结构化契约，供答案卡直接引用。"""
    if period_mode == "natural_month":
        span_note = (
            f"基期 {base_span.start}~{base_span.end} 与本期 "
            f"{current_span.start}~{current_span.end} 均为完整自然月"
        )
    else:
        span_note = (
            f"基期 {base_span.start}~{base_span.end} 与本期 "
            f"{current_span.start}~{current_span.end} 等长（{current_span.days} 天）"
        )
    if derived:
        span_note += "（基期由服务端推导）"
    parts = [f"period_mode={period_mode}", span_note]
    if drift:
        parts.append("存在口径版本不一致的指标，不出裸差值")
    else:
        parts.append("两期口径版本一致")
    if forced_block:
        parts.append(forced_block)
    return "；".join(parts)


def _metric_name(catalog: MetricCatalog, metric_id: str) -> str:
    try:
        return catalog.get(metric_id).name
    except Exception:  # noqa: BLE001 — a missing metric must not break the comparison
        return metric_id


def _drift_warning_for(
    catalog: MetricCatalog,
    metric_id: str,
    base_version: str,
    current_version: str,
) -> DriftWarning:
    """Build a drift warning for one metric whose caliber changed."""
    from .drift import DriftOption

    change_reason = ""
    change_date = ""
    approved_by = ""
    migration_note = ""

    try:
        metric = catalog.get(metric_id)
        for v in getattr(metric, "versions", ()):
            if v.semver not in (base_version, current_version):
                continue
            # 变更说明取「通往当前版本的那次变更」——
            # 它才是用户真正要看的理由。
            for change in v.change_log:
                change_reason = change.reason or change_reason
                change_date = change.date or change_date
                approved_by = change.approved_by or approved_by
                migration_note = change.migration_note or migration_note
    except Exception:  # noqa: BLE001 — a missing version chain still yields a warning
        pass

    return DriftWarning(
        metric_id=metric_id,
        metric_name=_metric_name(catalog, metric_id),
        versions=(
            {"semver": base_version, "role": "base"},
            {"semver": current_version, "role": "current"},
        ),
        change_reason=change_reason,
        change_date=change_date,
        approved_by=approved_by,
        migration_note=migration_note,
        options=(
            DriftOption("recompute_new", "按新口径重算历史（推荐）", recommended=True),
            DriftOption("recompute_old", "按旧口径重算当期"),
            DriftOption("annotate", "分别标注口径后并列展示"),
        ),
    )


# --- get_records --------------------------------------------------------

# **授权字段投影** —— 这些字段任何身份都能看。
_PUBLIC_RECORD_FIELDS = (
    "event_id",
    "event_type",
    "amount_cent",
    "occurred_at",
    "region_code",
    "channel",
    "branch_code",
    "store_code",
    "sku_code",
)

# **受限字段** —— 只有带对应能力才返回。
# 越权字段**根本不查**（不是查出来再过滤）——
# 查出来再过滤的风险是过滤逻辑写漏了。
_RESTRICTED_RECORD_FIELDS: dict[str, str] = {
    "source_ref": "view_technical_meta",
}

_RECORDS_PAGE_MAX = 100


def make_get_records_tool(
    *,
    ctx: RequestContext,
    database_path: Path,
    results: dict[str, AnalysisResult] | None = None,
) -> Callable[..., dict[str, Any]]:
    """get_records(result_id, limit, cursor) → 单据摘要（授权字段投影）。

    **只读自己 run 里的结果** —— 别人的 result_id 拿不到。
    """
    store: dict[str, AnalysisResult] = results if results is not None else {}

    def get_records(
        result_id: str,
        limit: int = 20,
        cursor: str = "",
    ) -> dict[str, Any]:
        authorize(ctx.identity, "run_analysis")

        result = store.get(result_id)
        if result is None:
            return {
                "ok": False,
                "code": "RESULT_NOT_FOUND",
                "message": "找不到该结果（可能不是本次运行产生的）",
            }
        if result.run_id != ctx.trace_id:
            return {
                "ok": False,
                "code": "RESULT_NOT_OWNED",
                "message": "只能下钻本次运行产生的结果",
            }

        refs = list(result.record_refs)
        if not refs:
            return {
                "ok": True,
                "tool_version": "get_records/1",
                "result_id": result_id,
                "count": 0,
                "records": [],
                "next_cursor": "",
                "note": "该结果没有关联单据",
            }

        try:
            size = int(limit)
        except (TypeError, ValueError):
            size = 20
        size = max(1, min(size, _RECORDS_PAGE_MAX))

        offset = 0
        if cursor:
            try:
                offset = max(0, int(cursor))
            except (TypeError, ValueError):
                offset = 0

        page_refs = refs[offset : offset + size]
        try:
            records = _fetch_records(
                database_path,
                page_refs,
                ctx=ctx,
            )
        except ExecutionError as exc:
            # 缺 DM 显式报错，绝不回退物理表拿数。
            return {
                "ok": False,
                "code": exc.code,
                "message": exc.message,
            }
        next_offset = offset + len(page_refs)
        next_cursor = str(next_offset) if next_offset < len(refs) else ""

        return {
            "ok": True,
            "tool_version": "get_records/1",
            "result_id": result_id,
            "count": len(records),
            "records": records,
            "next_cursor": next_cursor,
            "total_refs": len(refs),
        }

    return get_records


def _authorized_record_fields(ctx: RequestContext) -> list[str]:
    """Which fields this identity may see.

    **受限字段靠能力判定** —— 拿不到能力就不进查询列。
    """
    fields = list(_PUBLIC_RECORD_FIELDS)
    for field, capability in _RESTRICTED_RECORD_FIELDS.items():
        try:
            authorize(ctx.identity, capability)
        except Exception:  # noqa: BLE001 — no capability means no such column
            continue
        fields.append(field)
    return fields


def _records_table(database_path: Path) -> str:
    """下钻明细来源：只读 dm_cash（D0 Task 3）。

    旧库缺 DM 时**不回落** DWD/原始事件表 —— 缺视图由 _fetch_records
    显式报 DM_UNAVAILABLE，绝不在 ChatBI 请求中回退物理表。
    """
    return "dm_cash"


def _fetch_records(
    database_path: Path,
    refs: list[str],
    *,
    ctx: RequestContext,
) -> list[dict[str, Any]]:
    """Read the given records from dm_cash, projecting only authorized fields."""
    if not refs:
        return []
    authorize(ctx.identity, "run_analysis")
    from ..data.dm_views import verify_published_views
    from .executor import _json_value, _open_readonly, _table_columns
    from .catalog import (
        ACTIVE_MASKED_COLUMNS,
        ACTIVE_SCOPE_COLUMN,
        ACTIVE_SCOPE_RULES,
        resolve_scope_conditions,
        scope_predicate,
    )
    conn = _open_readonly(database_path)
    try:
        columns = _table_columns(conn, "dm_cash")
        if not columns:
            raise ExecutionError("DM_UNAVAILABLE", "单据视图不可用")
        if "dm_cash" in verify_published_views(conn):
            raise ExecutionError("DM_VIEW_DRIFT", "单据视图定义已变更")
        if hasattr(conn, "asset_fingerprint_drift") and conn.asset_fingerprint_drift({"dm_cash"}):
            raise ExecutionError("DM_VIEW_DRIFT", "单据视图定义或字段结构已变更")
    except BaseException:
        conn.close()
        raise
    from .capabilities import check_query_capabilities
    from .query_spec import QuerySpec
    from .catalog import load_catalog
    from ..core.assets import catalog_path
    check_query_capabilities(QuerySpec(metric_ids=["M01"]), ctx, database_path, load_catalog(catalog_path()))
    from .sql_guard import guard_chatbi_compiled

    fields = [field for field in _authorized_record_fields(ctx) if field in columns]
    column_list = ", ".join(fields)
    table = _records_table(database_path)
    params = {f"r{j}": ref for j, ref in enumerate(refs)}
    placeholders = ",".join(f":r{j}" for j in range(len(refs)))
    sql = f"SELECT {column_list} FROM {table} WHERE event_id IN ({placeholders})"
    conditions, denied = resolve_scope_conditions(
        ACTIVE_SCOPE_RULES.get(),
        ctx.identity.data_scopes,
        default_column=ACTIVE_SCOPE_COLUMN.get(),
    )
    scope_where = scope_predicate(conditions, denied, params)
    if scope_where:
        sql += " AND " + scope_where
    # 公共执行点过 DM 守卫：只允许 dm_cash，调用方不能放宽。
    guard_chatbi_compiled(sql, params, (table,))
    try:
        cursor = conn.execute(sql, params)
        cols = [item[0] for item in cursor.description or []]
        rows = [
            {cols[i]: _json_value(row[i]) for i in range(len(cols))}
            for row in cursor.fetchall()
        ]
        for row in rows:
            for column in ACTIVE_MASKED_COLUMNS.get().get(table, ()):
                if column in row:
                    row[column] = "***"
    except Exception as exc:
        # 缺 DM 视图必须显式失败 —— 绝不静默回退物理表。
        raise ExecutionError(
            "DM_UNAVAILABLE",
            f"DM 视图 {table} 不可用，单据下钻失败（不回退物理表）: {exc}",
        ) from exc
    finally:
        conn.close()

    by_id = {r["event_id"]: r for r in rows}
    # **按 refs 原序返回** —— 游标分页要稳定。
    return [by_id[r] for r in refs if r in by_id]
