"""Read-only SQL execution + query_metrics tool (T06).

Amounts stay integer cents in totals/rows; display layers convert to yuan.
Database path comes from the dataset manifest, never from model/user input.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.contracts import AnalysisResult, RequestContext
from ..core.identity import authorize
from .catalog import MetricCatalog, load_catalog
from .citation import build_caliber_citations
from .compiler import (
    ADS_CASH_TABLE,
    ADS_INVENTORY_TABLE,
    CASH_TABLE,
    DWD_CASH_TABLE,
    DWD_INVENTORY_TABLE,
    INVENTORY_TABLE,
    DERIVED_METRICS,
    CompiledQuery,
    CompileError,
    compile_query,
    compile_record_ref_query,
)
from .query_spec import QuerySpec, ValidatedSpec, validate_spec
from .sql_guard import guard_compiled


class ExecutionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)



def _probe_layer_population(
    conn_probe: sqlite3.Connection,
    database_path: Path,
) -> list[str]:
    """哪些分层表有列但没有数据 —— 即「数仓没加工」。

    **为什么要在这里查一遍**：数据质量门禁（QR-LAYER-012）挡的是「激活数据集」，
    但查询路径还有别的入口（人工替换的 sqlite 文件、旧数据集、直接调执行器）。
    编译器判断「有没有 ADS 表」的依据是**列数**而不是**行数**
    （见 compiler.py 的 `_has_table`），所以一个建好表、没灌数据的数据集
    会让每次查询静默返回空 —— 报表上看着像「这期间没业务」。

    这里把「表在但没数」这件事变成一条显式的 limitation，
    让结果自己承认「我不是没有业务，我是没加工」。
    """
    if not database_path.exists():
        return []
    findings: list[str] = []
    for table, source in (
        (ADS_CASH_TABLE, CASH_TABLE),
        (ADS_INVENTORY_TABLE, INVENTORY_TABLE),
    ):
        cols = [r[1] for r in conn_probe.execute(f"PRAGMA table_info({table})")]
        if not cols:
            # 表根本不存在 —— 那是「老数据集无分层」，编译器会回落明细表，
            # executor 会留另一条 limitation。这里不重复报。
            continue
        source_cols = [r[1] for r in conn_probe.execute(f"PRAGMA table_info({source})")]
        if not source_cols:
            continue
        source_rows = conn_probe.execute(f"SELECT COUNT(*) FROM {source}").fetchone()[0]
        if not source_rows:
            continue
        layer_rows = conn_probe.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if layer_rows == 0:
            findings.append(table)
    return findings

def _open_readonly(database_path: Path) -> sqlite3.Connection:
    path = Path(database_path)
    if not path.exists():
        raise ExecutionError("DATASET_MISSING", f"数据集不存在: {path.name}")
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def cents_to_yuan(cents: int | None) -> float | None:
    """Display helper: integer cents → yuan. Storage never uses this."""
    if cents is None:
        return None
    return cents / 100.0


def _eval_derived(metric_id: str, values: dict[str, Any]) -> Any:
    bases = DERIVED_METRICS[metric_id]
    if metric_id == "M03":
        return int(values.get("M01", 0) or 0) - int(values.get("M02", 0) or 0)
    if metric_id == "M06":
        denom = values.get("M04", 0) or 0
        if not denom:
            return None  # 零分母不适用
        return int(values.get("M01", 0) or 0) // int(denom)
    raise ExecutionError("DERIVED_UNSUPPORTED", f"未实现派生指标: {metric_id} (bases={bases})")


def _dry_plan(conn: sqlite3.Connection, query: CompiledQuery) -> list[str]:
    """执行前 EXPLAIN 预检（WrenAI dry-plan 设计借鉴，2026-10-25）。

    返回计划警告（全表扫描等），异常转结构化 CompileError——
    把 schema/语法类失败从执行期左移到计划期，错误可回喂自愈。
    """
    try:
        cur = conn.execute("EXPLAIN QUERY PLAN " + query.sql, dict(query.params))
        details = [str(r[-1]) for r in cur.fetchall()]
    except sqlite3.Error as exc:
        raise CompileError(
            "PLAN_FAILED",
            f"查询计划校验失败: {exc}（请检查期间/维度/筛选条件）",
        ) from exc
    warnings: list[str] = []
    scan_tables = [d for d in details if "SCAN" in d.upper() and "INDEX" not in d.upper()]
    if len(scan_tables) >= 2:
        warnings.append("多表全扫描（存在笛卡尔积风险），建议缩小期间或减少维度")
    elif scan_tables:
        warnings.append(f"全表扫描: {scan_tables[0]}（建议缩小期间）")
    return warnings


def _run_one(
    conn: sqlite3.Connection,
    query: CompiledQuery,
    row_budget: int,
    duration_budget_seconds: float | None = None,
) -> list[dict[str, Any]]:
    """Run one compiled query under the row cap and the duration cap.

    A8: the SQL duration cap used to be a number in a YAML file that
    nothing read. It is now enforced by a SQLite progress handler: the
    handler runs every N VM instructions, so a runaway query is
    interrupted instead of holding the request open until the HTTP client
    gives up.
    """
    params = dict(query.params)
    # hard row cap from budget — never trust the compiled limit alone
    limit = params.get("row_limit")
    if not isinstance(limit, int) or limit < 1:
        limit = 1
    params["row_limit"] = min(limit, row_budget)

    use_guard = bool(duration_budget_seconds and duration_budget_seconds > 0)
    timed_out = False
    if use_guard:
        deadline = time.perf_counter() + float(duration_budget_seconds)

        def _guard() -> int:
            nonlocal timed_out
            if time.perf_counter() > deadline:
                timed_out = True
                # Returning a non-zero value asks SQLite to abort the
                # statement. Raising here would be swallowed by sqlite3
                # and surface as a bare "interrupted" error, which says
                # nothing about why it stopped.
                return 1
            return 0

        conn.set_progress_handler(_guard, 1000)

    try:
        cur = conn.execute(query.sql, params)
        cols = [d[0] for d in cur.description or []]
        out: list[dict[str, Any]] = []
        for row in cur.fetchall():
            out.append({cols[i]: row[i] for i in range(len(cols))})
        return out
    except sqlite3.OperationalError as exc:
        if timed_out:
            raise ExecutionError(
                "BUDGET_EXCEEDED",
                f"SQL 执行超时（上限 {duration_budget_seconds}s）",
            ) from exc
        raise
    finally:
        if use_guard:
            conn.set_progress_handler(None, 0)


def _merge_metric_value(
    dest: dict[str, Any],
    metric_id: str,
    value: Any,
) -> None:
    """C2: additive metrics sum across rows; missing/None ignored."""
    if value is None:
        return
    if metric_id not in dest or dest[metric_id] is None:
        dest[metric_id] = value
    else:
        dest[metric_id] = dest[metric_id] + value


def execute_queries(
    queries: list[CompiledQuery],
    ctx: RequestContext,
    *,
    database_path: Path,
    dataset_id: str,
    catalog_version: str,
    period_or_as_of: dict[str, Any],
    scope_summary: str,
    metric_names: dict[str, str] | None = None,
    requested_metric_ids: tuple[str, ...] | None = None,
    # T36: 下钻用的单据 id。**用与主查询完全相同的 WHERE 编译**，
    # 所以下钻不可能超出授权范围。
    record_ref_query: CompiledQuery | None = None,
    # T33: 口径引用从指标目录投影 —— 答案卡的口径不是模型写的。
    catalog: MetricCatalog | None = None,
    # T40 补：探测到「分层表有列但没数据」时传进来 —— 结果必须自己承认这一点。
    empty_layer_tables: tuple[str, ...] = (),
) -> AnalysisResult:
    """Execute compiled read-only queries and assemble an AnalysisResult."""
    if not queries:
        raise ExecutionError("EMPTY_QUERIES", "没有可执行的已编译查询")

    max_exec = ctx.budget.max_sql_executions_per_turn
    if len(queries) > max_exec:
        raise ExecutionError(
            "BUDGET_EXCEEDED",
            f"SQL 执行预算不足: 需要 {len(queries)} > {max_exec}",
        )

    # I4: parse + allowlist gate after compile_query, before any sqlite execute.
    for query in queries:
        guard_compiled(
            query.sql,
            query.params,
            allowed_tables=query.allowed_tables,
        )

    row_budget = ctx.budget.max_sql_rows
    # A8: the SQL duration cap, now actually enforced (see _run_one).
    sql_duration_budget = float(getattr(ctx.budget, "max_sql_duration_seconds", 0) or 0)
    conn = _open_readonly(database_path)
    plan_warnings: list[str] = []
    # T31: wall clock for guard + EXPLAIN dry-plan + the actual SELECTs.
    exec_started = time.perf_counter()
    try:
        # dry-plan 预检（P0-2）：EXPLAIN 先行，计划失败/风险在执行前暴露
        for query in queries:
            plan_warnings.extend(_dry_plan(conn, query))
        totals: dict[str, Any] = {}
        derived_ids: list[str] = []
        sql_parts: list[str] = []
        params_dump: dict[str, Any] = {}
        event_count = 0
        fact_results: list[tuple[CompiledQuery, list[dict[str, Any]]]] = []

        for qi, query in enumerate(queries):
            sql_parts.append(query.sql)
            for k, v in query.params.items():
                params_dump[f"q{qi}.{k}"] = v
            derived_ids.extend(query.derived_metric_ids)
            rows = _run_one(conn, query, row_budget, sql_duration_budget)
            fact_results.append((query, rows))
            for row in rows:
                if query.layer == "ads":
                    # ADS 查询按 metric_id 分行：一个维度组合会有多行
                    # （每个指标一行）。指标值从 metric_value 取，
                    # 事件数只有一行计入（否则重复计数）。
                    mid = str(row.get("metric_id") or "")
                    value = row.get("metric_value")
                    if mid:
                        _merge_metric_value(totals, mid, value)
                    event_count += int(row.get("event_count") or 0) if mid == (
                        query.metric_ids[0] if query.metric_ids else ""
                    ) else 0
                    continue
                event_count += int(row.get("event_count") or 0)
                for mid in query.metric_ids:
                    alias = mid.lower()
                    if alias in row:
                        _merge_metric_value(totals, mid, row[alias])

        # derived metrics from base totals
        for mid in dict.fromkeys(derived_ids):
            totals[mid] = _eval_derived(mid, totals)

        # rebuild rows as business dicts when grouping was requested
        group_by: tuple[str, ...] = ()
        for query in queries:
            if query.group_by:
                group_by = query.group_by
                break

        business_rows: list[dict[str, Any]] = []
        if group_by:
            # I3: outer-align metrics across fact queries on group_by dim tuples.
            aligned: dict[tuple[Any, ...], dict[str, Any]] = {}
            key_order: list[tuple[Any, ...]] = []
            for query, rows in fact_results:
                for row in rows:
                    key = tuple(row.get(dim) for dim in group_by)
                    slot = aligned.get(key)
                    if slot is None:
                        slot = {dim: row.get(dim) for dim in group_by}
                        slot["event_count"] = 0
                        aligned[key] = slot
                        key_order.append(key)
                    if query.layer == "ads":
                        # ADS 行按 metric_id 区分：值累加到对应指标，
                        # 事件数只在首个指标行计一次（否则按指标数翻倍）。
                        mid = str(row.get("metric_id") or "")
                        if mid:
                            _merge_metric_value(slot, mid, row.get("metric_value"))
                        if mid == (query.metric_ids[0] if query.metric_ids else ""):
                            slot["event_count"] = int(slot.get("event_count") or 0) + int(
                                row.get("event_count") or 0
                            )
                        continue
                    for mid in query.metric_ids:
                        alias = mid.lower()
                        if alias in row:
                            _merge_metric_value(slot, mid, row[alias])
                    slot["event_count"] = int(slot.get("event_count") or 0) + int(
                        row.get("event_count") or 0
                    )

            for key in key_order:
                slot = aligned[key]
                item: dict[str, Any] = {dim: slot.get(dim) for dim in group_by}
                for mid in (requested_metric_ids or tuple(sorted(totals))):
                    if mid in DERIVED_METRICS:
                        # I3: derived from merged base values after alignment
                        item[mid] = _eval_derived(mid, slot)
                    else:
                        # outer-align: fact family with no row for this key → 0
                        item[mid] = slot.get(mid, 0)
                item["event_count"] = slot.get("event_count", 0)
                business_rows.append(item)

        requested = requested_metric_ids or tuple(sorted(totals))
        ordered_totals = {mid: totals.get(mid) for mid in requested}
        for mid in requested:
            if mid not in ordered_totals or ordered_totals[mid] is None:
                ordered_totals[mid] = 0 if mid not in DERIVED_METRICS else _eval_derived(mid, totals)

        status = "no_data" if event_count == 0 else "completed"
        limitations: list[str] = []
        if status == "no_data":
            limitations.append("所选期间/时点无匹配事件（非实际零业务值）")
        # T40: 降级留痕。数据集没有 ADS 表时口径退回明细表计算，
        # 这必须让调用方知道 —— 不能悄悄换一套口径。
        if any(q.layer != "ads" for q in queries):
            limitations.append(
                "该数据集无应用指标层（ads_）表，口径已回退到明细表计算（非标准口径路径）"
            )
        # T40 补：**空的分层表比没有分层表更危险**。
        # 没有 ADS 表 -> 回落明细表，至少口径还是算出来的（只是非标准路径）。
        # 有 ADS 表但没数据 -> 查询命中它、返回空、看上去像「这期间没业务」。
        # 所以这一条必须说清楚：不是没业务，是没加工。
        if empty_layer_tables:
            limitations.append(
                "该数据集的分层表存在但没有数据（"
                + ", ".join(empty_layer_tables)
                + "）：查询命中空表，0 结果不等于业务为 0，请先重跑分层加工链"
            )
        # dry-plan 计划警告随结果透出（提示层，不作废查询）
        limitations.extend(plan_warnings[:2])

        # T33: 口径引用 —— 从指标目录投影，不是模型写的自由文本。
        caliber_citations = build_caliber_citations(
            catalog if catalog is not None else MetricCatalog("v1", "Asia/Shanghai", {}),
            requested,
            # period_or_as_of 是扁平的：要么 {"start","end","tz"}，要么 {"as_of"}
            period=(
                period_or_as_of
                if isinstance(period_or_as_of, dict) and "start" in period_or_as_of
                else None
            ),
            as_of=(
                period_or_as_of.get("as_of")
                if isinstance(period_or_as_of, dict)
                else None
            ),
        )
        metric_versions = {c.metric_id: c.semver for c in caliber_citations if c.semver}

        # T36: 取单据 id（供 get_records 下钻）。失败不阻断主结果 ——
        # 下钻是附加能力，不该让主查询白跑。
        record_refs: list[str] = []
        if record_ref_query is not None:
            try:
                guard_compiled(
                    record_ref_query.sql,
                    record_ref_query.params,
                    allowed_tables=record_ref_query.allowed_tables,
                )
                ref_rows = _run_one(conn, record_ref_query, row_budget)
                record_refs = [
                    str(r.get("event_id"))
                    for r in ref_rows
                    if r.get("event_id")
                ]
            except (sqlite3.Error, CompileError):
                record_refs = []

        return AnalysisResult(
            result_id=f"res-{uuid.uuid4().hex[:16]}",
            run_id=ctx.trace_id,
            query_hash="|".join(q.query_hash for q in queries),
            dataset_id=dataset_id,
            catalog_version=catalog_version,
            metric_definitions=dict(metric_names or {}),
            rows=business_rows,
            totals=ordered_totals,
            period_or_as_of=dict(period_or_as_of),
            scope_summary=scope_summary,
            data_cutoff=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            status=status,  # type: ignore[arg-type]
            limitations=limitations,
            record_refs=record_refs,
            metric_versions=metric_versions,
            caliber=caliber_citations,
            compiled_sql=";\n".join(sql_parts) if sql_parts else None,
            sql_params=params_dump,
        )
    finally:
        conn.close()
        _record_sql_exec(ctx, (time.perf_counter() - exec_started) * 1000.0)


def query_metrics(
    spec: QuerySpec | dict[str, Any],
    ctx: RequestContext,
    *,
    database_path: Path,
    dataset_id: str,
    catalog: MetricCatalog | None = None,
) -> AnalysisResult:
    """Controlled query tool: QuerySpec → validated compile → read-only execute.

    Returns AnalysisResult (business contract). Internal SQL lives on the result
    only for ops and is stripped by project_business_result().
    """
    if catalog is None:
        from ..core.assets import catalog_path

        catalog = load_catalog(catalog_path())

    # C1: capability check at tool boundary — model cannot skip authorization.
    authorize(ctx.identity, "run_analysis")

    if isinstance(spec, dict):
        spec = QuerySpec(**spec)

    validated: ValidatedSpec = validate_spec(spec, ctx, catalog=catalog)
    # 库表探测：dim_* 表存在才 JOIN 出中文名；事实表实际列决定新维度可用性
    # （toy/老 schema 无 v2 维度列 → 编译期 DIM_UNAVAILABLE 400，不留到执行期 500）
    conn_probe = _open_readonly(database_path)
    try:
        cur = conn_probe.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('dim_region','dim_branch','dim_store','dim_sku')"
        )
        dim_tables = frozenset(r[0] for r in cur.fetchall())
        fact_columns: dict[str, frozenset[str]] = {}
        for table in (
            CASH_TABLE,
            INVENTORY_TABLE,
            ADS_CASH_TABLE,
            ADS_INVENTORY_TABLE,
            DWD_CASH_TABLE,
            DWD_INVENTORY_TABLE,
        ):
            cols = [r[1] for r in conn_probe.execute(f"PRAGMA table_info({table})")]
            fact_columns[table] = frozenset(cols)
        # T40 补：分层表「有列但没数据」要当场发现，而不是等结果为空才发现。
        empty_layer_tables = _probe_layer_population(conn_probe, database_path)
    finally:
        conn_probe.close()
    compile_started = time.perf_counter()
    queries = compile_query(
        validated, dim_tables=dim_tables, fact_columns=fact_columns
    )
    _record_sql_compile(ctx, (time.perf_counter() - compile_started) * 1000.0)

    # T36: 下钻查询与主查询同 WHERE —— 复用同一份编译结果，
    # 保证「主查询看不到的，下钻也看不到」。
    record_ref_query = compile_record_ref_query(
        validated, dim_tables=dim_tables, fact_columns=fact_columns
    )

    metric_names = {
        mid: catalog.get(mid).name
        for mid in validated.metric_ids
        if mid in catalog.metrics
    }
    # Truthful summary: scopes are enforced via SQL region_code IN (...)
    scope_summary = (
        "region_code IN [" + ", ".join(validated.scope_data) + "] (enforced in SQL)"
        if "CN-ALL" not in validated.scope_data and "*" not in validated.scope_data
        else "全部地区（CN-ALL 全局范围）"
    )

    return execute_queries(
        queries,
        ctx,
        database_path=database_path,
        empty_layer_tables=tuple(empty_layer_tables),
        dataset_id=dataset_id,
        catalog_version=validated.catalog_version,
        period_or_as_of=validated.period or {"as_of": validated.as_of},
        scope_summary=scope_summary,
        metric_names=metric_names,
        requested_metric_ids=validated.metric_ids,
        catalog=catalog,
        record_ref_query=record_ref_query,
    )


def _record_sql_compile(ctx: RequestContext, milliseconds: float) -> None:
    """Report SQL compilation latency to the turn collector (if any)."""
    collector = getattr(ctx, "metrics", None)
    if collector is None:
        return
    try:
        collector.record_sql_compile(duration_ms=milliseconds, trace_id=ctx.trace_id)
    except Exception:  # noqa: BLE001 — instrumentation must never break a query
        pass


def _record_sql_exec(ctx: RequestContext, milliseconds: float) -> None:
    """Report SQL execution latency to the turn collector (if any)."""
    collector = getattr(ctx, "metrics", None)
    if collector is None:
        return
    try:
        collector.record_sql_exec(duration_ms=milliseconds, trace_id=ctx.trace_id)
    except Exception:  # noqa: BLE001 — instrumentation must never break a query
        pass


__all__ = [
    "ExecutionError",
    "execute_queries",
    "query_metrics",
    "cents_to_yuan",
    "CompiledQuery",
]
