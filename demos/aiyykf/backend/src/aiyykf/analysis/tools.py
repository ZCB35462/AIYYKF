"""Analysis tools: query_metrics / list_metrics registered on ToolRegistry (T07).

ToolRegistry.invoke only calls fn(**args), so the RequestContext is bound via
closure at registration time. Tool results never widen authorization; each
invocation re-authorizes (including cache hits).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from ..agents.registry import ToolRegistry
from ..core.contracts import AnalysisResult, RequestContext
from ..core.identity import AccessDenied, authorize
from .catalog import MetricCatalog, load_catalog
from .compare import (
    COMPARE_PERIODS_PARAMETERS,
    GET_RECORDS_PARAMETERS,
    make_compare_periods_tool,
    make_get_records_tool,
)
from .compiler import CompileError
from .executor import ExecutionError, query_metrics
from .state import (
    LIST_METRICS_TOOL_VERSION,
    QUERY_METRICS_TOOL_VERSION,
    cache_key,
)


LIST_METRICS_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "topic": {
            "type": "string",
            "description": "主题/关键词，按指标名或别名过滤；可省略返回全部",
        }
    },
    "required": [],
}

QUERY_METRICS_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "metric_ids": {
            "type": "array",
            "description": "指标 ID 列表，如 ['M01','M02','M03']",
        },
        "period": {
            "type": "object",
            "description": (
                "期间 {'start':'YYYY-MM-DD','end':'YYYY-MM-DD','tz':'Asia/Shanghai'}，"
                "与 as_of 互斥。左闭右开区间 [start, end)："
                "查询某月时 end 必须是下个月 1 号（如 2 月 end 写 2026-03-01），"
                "不能写当月最后一天。"
            ),
        },
        "as_of": {
            "type": "string",
            "description": "时点 YYYY-MM-DD，与 period 互斥；快照指标必填",
        },
        "group_by": {
            "type": "array",
            "description": "分组维度列表，如 ['region']",
        },
        "filters": {
            "type": "array",
            "description": (
                "过滤条件 [{'field':..,'op':..,'value':..}]。"
                "op 只能取 'eq' / 'in' / 'gte' / 'lte' / 'gt' / 'lt'，"
                "不要用 SQL 符号 '=' 或 '>='。"
            ),
        },
        "order_by": {
            "type": "array",
            "description": "排序 [{'field':..,'direction':'asc'|'desc'}]",
        },
        "limit": {
            "type": "integer",
            "description": "行数上限 1..500，默认 20",
        },
    },
    "required": ["metric_ids"],
}

FIND_METRIC_PERIODS_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "metric_id": {
            "type": "string",
            "description": "指标 ID，如 'M03'",
        },
        "target_cents": {
            "type": "integer",
            "description": "已知的指标合计值（整数分）",
        },
        "tolerance_cents": {
            "type": "integer",
            "description": "匹配容差（整数分），默认 0",
        },
    },
    "required": ["metric_id", "target_cents"],
}

# Reverse lookup scans one controlled query per month; keep it bounded.
_MAX_SCAN_MONTHS = 36


def _default_catalog() -> MetricCatalog:
    from ..core.assets import catalog_path

    return load_catalog(catalog_path())


def make_list_metrics_tool(catalog: MetricCatalog | None = None, *,
                           available_metric_ids: set[str] | None = None,
                           supported_dimensions: dict[str, tuple[str, ...]] | None = None) -> Callable[..., dict[str, Any]]:
    """list_metrics(topic?) → catalog entries matching name/alias/id."""
    if catalog is None:
        catalog = _default_catalog()

    def list_metrics(topic: str = "") -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        needle = (topic or "").strip()
        matched = 0
        for mid in catalog.metric_ids:
            if available_metric_ids is not None and mid not in available_metric_ids:
                continue
            m = catalog.get(mid)
            if needle and not (
                needle == mid
                or needle in m.name
                or any(needle in a for a in m.aliases)
            ):
                continue
            matched += 1
            items.append(
                {
                    "metric_id": mid,
                    "name": m.name,
                    "grain": m.grain,
                    "unit": m.unit,
                    "aliases": list(m.aliases),
                    "supported_dimensions": list((supported_dimensions or {}).get(mid, m.dimensions)),
                }
            )
        # 兜底：topic 命中为空时回退全量。模型常传"指标""metric"这类通用词，
        # 字面子串匹配会返回空列表，让模型误判"没有可用指标"而放弃。
        # 回退时在 summary 里标注，让调用方知道这是兜底而非精确命中。
        fell_back = False
        if not items and needle:
            fell_back = True
            needle = ""
            for mid in catalog.metric_ids:
                if available_metric_ids is not None and mid not in available_metric_ids:
                    continue
                m = catalog.get(mid)
                items.append(
                    {
                        "metric_id": mid,
                        "name": m.name,
                        "grain": m.grain,
                        "unit": m.unit,
                        "aliases": list(m.aliases),
                        "supported_dimensions": list((supported_dimensions or {}).get(mid, m.dimensions)),
                    }
                )
        return {
            "catalog_version": catalog.version,
            "tool_version": LIST_METRICS_TOOL_VERSION,
            "count": len(items),
            "metrics": items[:20],
            "topic": topic or "",
            "fallback_full_catalog": fell_back,
        }

    return list_metrics


def _record_tool(ctx: RequestContext, milliseconds: float) -> None:
    """Report a tool invocation's latency to the turn collector (if any)."""
    collector = getattr(ctx, "metrics", None)
    if collector is None:
        return
    try:
        collector.record_tool_call(duration_ms=milliseconds, trace_id=ctx.trace_id)
    except Exception:  # noqa: BLE001 — instrumentation must never break a tool call
        pass


def make_query_metrics_tool(
    *,
    ctx: RequestContext,
    database_path: Path,
    dataset_id: str,
    catalog: MetricCatalog | None = None,
    results: dict[str, AnalysisResult] | None = None,
    cache: dict[str, str] | None = None,
    fact_ids: list[str] | None = None,
) -> Callable[..., dict[str, Any]]:
    """query_metrics(spec fields) → compact AnalysisResult summary.

    ctx is bound here because ToolRegistry.invoke passes only fn(**args).
    A cache hit still re-authorizes before the cached result is served.
    """
    if catalog is None:
        catalog = _default_catalog()
    store: dict[str, AnalysisResult] = results if results is not None else {}
    result_cache: dict[str, str] = cache if cache is not None else {}

    def _resolve_metric_versions(
        catalog,
        spec_dict: dict[str, Any],
    ) -> list[str]:
        """Which caliber version each metric resolves to for this query.

        Best-effort: a metric whose version cannot be resolved (invalid date,
        overlapping ranges) contributes a marker rather than breaking the
        cache-key computation — the real validation happens downstream and
        will reject the query properly.
        """
        from .caliber import CaliberError, resolve_version
        # 计划 25 后 query_spec 不再导出 _caliber_as_of（as_of 就地从
        # spec_dict 取）；该 import 是重构遗留的死引用，删除即恢复查询路径。
        from datetime import date

        as_of_text = spec_dict.get("as_of")
        if not as_of_text:
            period = spec_dict.get("period") or {}
            as_of_text = period.get("start")
        try:
            as_of = (
                date.fromisoformat(str(as_of_text)[:10])
                if as_of_text
                else date.today()
            )
        except ValueError:
            as_of = date.today()
        out: list[str] = []
        for mid in spec_dict.get("metric_ids") or []:
            metric = catalog.metrics.get(mid)
            if metric is None or not metric.versions:
                out.append(f"{mid}@unknown")
                continue
            try:
                version = resolve_version(metric.versions, as_of, mid)
                out.append(f"{mid}@{version.semver}")
            except CaliberError:
                out.append(f"{mid}@unresolved")
        return out

    def query_metrics_tool(
        metric_ids: list[str],
        period: dict[str, Any] | None = None,
        as_of: str | None = None,
        group_by: list[str] | None = None,
        filters: list[dict[str, Any]] | None = None,
        order_by: list[dict[str, Any]] | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        spec_dict: dict[str, Any] = {
            "metric_ids": metric_ids,
            "period": period,
            "as_of": as_of,
            "group_by": group_by or [],
            "filters": filters or [],
            "order_by": order_by or [],
            "limit": limit,
        }

        # C1: capability check at the tool boundary — model cannot skip it.
        # Cached reads re-authorize too: cache is not a permission grant.
        try:
            authorize(ctx.identity, "run_analysis")
        except AccessDenied as exc:
            # registry flattens exceptions to TOOL_ERROR summaries; keep a
            # stable marker so the graph can classify this as a denial.
            raise RuntimeError(f"ACCESS_DENIED: {exc}") from exc

        from .capabilities import check_query_capabilities, dataset_fingerprint
        from .query_spec import QuerySpec, validate_spec
        checked_spec = QuerySpec(**spec_dict)
        validate_spec(checked_spec, ctx, catalog=catalog)
        check_query_capabilities(checked_spec, ctx, database_path, catalog)

        # T32: the cache key binds the caliber versions actually in effect.
        # A per-metric caliber change does not bump the global catalog_version,
        # so without this the old number would still be served from cache.
        key = cache_key(
            spec=spec_dict,
            scope=sorted(ctx.identity.data_scopes),
            catalog_version=catalog.version,
            dataset_id=dataset_id,
            tool_version=QUERY_METRICS_TOOL_VERSION,
            metric_versions=_resolve_metric_versions(catalog, spec_dict),
        )
        key += ":" + dataset_fingerprint(database_path)
        started = time.perf_counter()
        if key in result_cache:
            cached_id = result_cache[key]
            if cached_id in store:
                result = store[cached_id]
                if fact_ids is not None:
                    # C05：答案锚点只认承载事实的主查询（缓存命中也记）
                    fact_ids.append(cached_id)
                compact = _compact_result(result, cached=True, spec=spec_dict)
                _record_tool(ctx, (time.perf_counter() - started) * 1000.0)
                return compact

        try:
            result = query_metrics(
                spec_dict,
                ctx,
                database_path=database_path,
                dataset_id=dataset_id,
                catalog=catalog,
            )
        except AccessDenied as exc:
            _record_tool(ctx, (time.perf_counter() - started) * 1000.0)
            raise RuntimeError(f"ACCESS_DENIED: {exc}") from exc
        store[result.result_id] = result
        result_cache[key] = result.result_id
        if fact_ids is not None:
            # C05：答案锚点 = 承载答案事实的主查询结果；
            # find/compare 的逐期扫描结果不得顶替锚点（单 ask 双 result_id 之源）。
            fact_ids.append(result.result_id)
        compact = _compact_result(result, cached=False, spec=spec_dict)
        _record_tool(ctx, (time.perf_counter() - started) * 1000.0)
        return compact

    return query_metrics_tool


def _compact_result(
    result: AnalysisResult, *, cached: bool, spec: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Business payload for the model + graph.

    Key order matters: result_id/status/totals come first so they survive
    ToolObservation.summary's 500-char truncation when rows are large.
    """
    return {
        "result_id": result.result_id,
        "status": result.status,
        "totals": result.totals,
        "metric_ids": [m for m in result.metric_definitions],
        "period_or_as_of": result.period_or_as_of,
        "row_count": len(result.rows),
        "rows": result.rows,
        "limitations": result.limitations,
        "cached": cached,
        # T33: 口径版本与口径引用随结果一起给模型 ——
        # 模型不该凭记忆描述口径，它只能引用已经算好的结构化字段。
        "metric_versions": result.metric_versions,
        "caliber": [c.model_dump() for c in result.caliber],
        # 技术核对用：真实执行的只读 SQL。放末尾——摘要被截断时
        # 业务字段（result_id/status/totals/rows）优先存活，前端正则回退可提取
        "sql": result.compiled_sql,
        # few-shot 回收用：本次受控查询的意图参数回显（同放末尾）
        "spec": spec,
    }


# 反向找数的月份水位只从 DM 消费视图内省 —— 不再扫物理表（D0 Task 3）。
_DM_MONTH_SOURCES = ("dm_cash", "dm_inventory")


def _data_month_bounds(database_path: Path) -> tuple[str, str] | None:
    """Min/max YYYY-MM over DM 视图（只读内省）。

    缺 DM 视图时抛 ExecutionError('DM_UNAVAILABLE') —— 反向找数与主问数
    同一条边界：只经已发布 DM 视图执行 SQL，绝不回退物理表。
    """
    import sqlite3

    from .sql_guard import guard_chatbi_compiled

    con = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
    try:
        views = {
            r[0]
            for r in con.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }
        present = [t for t in _DM_MONTH_SOURCES if t in views]
        if not present:
            raise ExecutionError(
                "DM_UNAVAILABLE",
                "缺 DM 消费视图，反向找数不可用（不回退物理表）",
            )
        months: list[str] = []
        for table in present:
            sql = f"SELECT MIN(occurred_at), MAX(occurred_at) FROM {table}"
            guard_chatbi_compiled(sql, {}, (table,))
            lo, hi = con.execute(sql).fetchone()
            months += [str(x)[:7] for x in (lo, hi) if x]
        if not months:
            return None
        return min(months), max(months)
    finally:
        con.close()


def _month_list(first: str, last: str) -> list[str]:
    y, m = int(first[:4]), int(first[5:7])
    ly, lm = int(last[:4]), int(last[5:7])
    out: list[str] = []
    while (y, m) <= (ly, lm) and len(out) <= _MAX_SCAN_MONTHS:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def _next_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    if m == 12:
        return f"{y + 1:04d}-01-01"
    return f"{y:04d}-{m + 1:02d}-01"


def make_find_metric_periods_tool(
    *,
    ctx: RequestContext,
    database_path: Path,
    dataset_id: str,
    catalog: MetricCatalog | None = None,
    results: dict[str, AnalysisResult] | None = None,
) -> Callable[..., dict[str, Any]]:
    """Reverse lookup: which accounting months total to a known value.

    Motivation (2026-10-23, holdout-002): asking 「M03=20000 分对应哪个会计
    期间」 previously burned the whole tool budget on blind window probing. This
    tool answers in one bounded call — one controlled query per month, every
    invocation re-authorized and SQL-guarded exactly like query_metrics.
    """
    if catalog is None:
        catalog = _default_catalog()
    store: dict[str, AnalysisResult] = results if results is not None else {}

    def find_metric_periods_tool(
        metric_id: str, target_cents: int, tolerance_cents: int = 0
    ) -> dict[str, Any]:
        from .query_spec import ValidationException

        try:
            authorize(ctx.identity, "run_analysis")
        except AccessDenied as exc:
            raise RuntimeError(f"ACCESS_DENIED: {exc}") from exc

        try:
            bounds = _data_month_bounds(database_path)
        except ExecutionError as exc:
            # 缺 DM 显式失败 —— 不回退物理表、不伪装成 NO_DATA。
            return {
                "status": "error",
                "error_code": exc.code,
                "message": exc.message,
            }
        if bounds is None:
            return {
                "status": "error",
                "error_code": "NO_DATA",
                "message": "数据集中没有可扫描的事件月份",
            }
        months = _month_list(*bounds)
        matches: list[dict[str, Any]] = []
        for month in months:
            spec_dict: dict[str, Any] = {
                "metric_ids": [metric_id],
                "period": {
                    "start": f"{month}-01",
                    "end": _next_month(month),
                    "tz": "Asia/Shanghai",
                },
                "group_by": [],
                "filters": [],
                "order_by": [],
                "limit": 20,
            }
            try:
                result = query_metrics(
                    spec_dict,
                    ctx,
                    database_path=database_path,
                    dataset_id=dataset_id,
                    catalog=catalog,
                )
            except AccessDenied as exc:
                raise RuntimeError(f"ACCESS_DENIED: {exc}") from exc
            except ValidationException as exc:
                return {
                    "status": "error",
                    "error_code": exc.code,
                    "message": exc.message,
                }
            except (CompileError, ExecutionError) as exc:
                # 缺 DM / 守卫拒绝等显式失败，沿错误码透出（DM_UNAVAILABLE 等）。
                return {
                    "status": "error",
                    "error_code": exc.code,
                    "message": exc.message,
                }
            store[result.result_id] = result
            total = result.totals.get(metric_id)
            if total is not None and abs(int(total) - int(target_cents)) <= int(
                tolerance_cents
            ):
                matches.append(
                    {
                        "month": month,
                        "value_cents": int(total),
                        "result_id": result.result_id,
                    }
                )
        return {
            "status": "ok",
            "metric_id": metric_id,
            "target_cents": int(target_cents),
            "tolerance_cents": int(tolerance_cents),
            "months_scanned": len(months),
            "matches": matches,
        }

    return find_metric_periods_tool


ASSET_DISCOVERY_PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "question": {
            "type": "string",
            "description": "用户的业务问题原文",
        },
    },
    "required": ["question"],
}


def make_asset_discovery_tool(
    *,
    ctx: RequestContext,
    semantic_model: Any,
    catalog: MetricCatalog | None = None,
    fewshot: Any = None,
    database_path: Path | None = None,
) -> Callable[..., dict[str, Any]]:
    """find_business_metrics(question) → 业务候选/澄清（M1-S02）。

    只回业务身份（metric_id + 业务口径名）与澄清原因 —— **不含物理视图/SQL**，
    模型也没有提交 view/SQL 的入口；候选检索前先做授权/发布过滤。
    """
    from .asset_discovery import discover_assets

    def find_business_metrics(question: str = "") -> dict[str, Any]:
        available = None
        if database_path is not None:
            from .capabilities import resolve_capabilities
            available = {c.metric_id for c in resolve_capabilities(catalog=catalog or _default_catalog(),
                database_path=database_path, identity=ctx.identity) if c.available}
        result = discover_assets(
            question, ctx, semantic_model, catalog=catalog, fewshot=fewshot,
            available_metric_ids=available,
        )
        return {
            "status": result.status,
            "candidates": [
                {"metric_id": c.metric_id, "name": c.label, "basis": c.basis}
                for c in result.candidates
            ],
            "clarifications": [
                {"code": c.code, "reason": c.reason, "options": list(c.options)}
                for c in result.clarifications
            ],
            "dimension_values": [
                {"dimension": d.dimension, "value": d.value}
                for d in result.dimension_values
            ],
        }

    return find_business_metrics


def register_analysis_tools(
    registry: ToolRegistry,
    *,
    ctx: RequestContext,
    database_path: Path,
    dataset_id: str,
    catalog: MetricCatalog | None = None,
    results: dict[str, AnalysisResult] | None = None,
    cache: dict[str, str] | None = None,
    fact_ids: list[str] | None = None,
    semantic_model: Any | None = None,
    fewshot: Any | None = None,
) -> dict[str, Any]:
    """Register query_metrics + list_metrics. Returns the shared result store.

    传入 semantic_model 时额外注册 find_business_metrics（M1-S02 业务词发现）；
    不传则不改变既有工具面（零漂移）。
    """
    if catalog is None:
        catalog = _default_catalog()
    store: dict[str, AnalysisResult] = results if results is not None else {}
    def list_available_metrics(topic: str = ""):
        from .capabilities import resolve_capabilities
        caps = resolve_capabilities(catalog=catalog, database_path=database_path, identity=ctx.identity)
        available = {c.metric_id: c.dimensions for c in caps if c.available}
        return make_list_metrics_tool(catalog, available_metric_ids=set(available),
            supported_dimensions=available)(topic)

    registry.register(
        name="list_metrics",
        fn=list_available_metrics,
        parameters=LIST_METRICS_PARAMETERS,
        description="按主题列出可用指标（指标 ID、名称、粒度、单位、别名）",
    )
    if semantic_model is not None:
        registry.register(
            name="find_business_metrics",
            fn=make_asset_discovery_tool(
                ctx=ctx,
                semantic_model=semantic_model,
                catalog=catalog,
                fewshot=fewshot,
                database_path=database_path,
            ),
            parameters=ASSET_DISCOVERY_PARAMETERS,
            description=(
                "业务词发现与歧义澄清：返回候选业务指标/澄清原因/维度值别名；"
                "同名异义请先向用户澄清业务口径，不提交视图或 SQL"
            ),
        )
    registry.register(
        name="query_metrics",
        fn=make_query_metrics_tool(
            ctx=ctx,
            database_path=database_path,
            dataset_id=dataset_id,
            catalog=catalog,
            results=store,
            cache=cache,
            fact_ids=fact_ids,
        ),
        parameters=QUERY_METRICS_PARAMETERS,
        description="按指标/期间/范围执行受控只读查询，返回整数分单位的合计",
    )
    registry.register(
        name="compare_periods",
        fn=make_compare_periods_tool(
            ctx=ctx,
            database_path=database_path,
            dataset_id=dataset_id,
            catalog=catalog,
            results=store,
        ),
        parameters=COMPARE_PERIODS_PARAMETERS,
        description=(
            "跨期对比：同一批指标在两个期间的值、差值与比值。"
            "**两期口径版本不一致时不返回差值** —— 差值没有意义，"
            "改为返回口径漂移警告与三条出路（按新口径重算 / 按旧口径重算 / 分别标注并列）。"
        ),
    )
    registry.register(
        name="get_records",
        fn=make_get_records_tool(
            ctx=ctx,
            database_path=database_path,
            results=store,
        ),
        parameters=GET_RECORDS_PARAMETERS,
        description=(
            "单据下钻：按 result_id 取本次运行产生的关联单据摘要。"
            "只返回授权字段 —— 越权字段根本不查。"
        ),
    )
    registry.register(
        name="find_metric_periods",
        fn=make_find_metric_periods_tool(
            ctx=ctx,
            database_path=database_path,
            dataset_id=dataset_id,
            catalog=catalog,
            results=store,
        ),
        parameters=FIND_METRIC_PERIODS_PARAMETERS,
        description=(
            "反向期间查询：已知某指标的合计值（整数分），按月扫描数据集，"
            "返回合计等于该值的会计期间列表；适合「某值对应哪个期间」类问题"
        ),
    )
    return store
