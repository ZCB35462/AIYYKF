"""Analysis HTTP API: controlled query + render (T08)."""

from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Cookie, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..agents.model_gateway import ModelGateway
from ..agents.summary import is_json_like, salvage_json
from ..analysis.compiler import CompileError
from ..analysis.comparison import (
    ComparabilityError,
    PeriodSpan,
    SideFacts,
    evaluate_change,
    recheck_comparability,
)
from ..analysis.executor import ExecutionError, query_metrics
from ..analysis.query_spec import ValidationException
from ..analysis.render import (
    ModelClaim,
    RenderError,
    ResultFact,
    build_export_payload,
    render_analysis,
)
from ..core.audit import AuditLog, log_error_response
from ..core.dependencies import get_model_gateway
from ..core.identity import AccessDenied, AccountStore
from ..core.metrics import MetricsCollector
from ..core.policy import policy_budget

SESSION_COOKIE = "session"


class PeriodModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str
    end: str
    tz: str = "Asia/Shanghai"


class ClaimIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["explain", "compare", "next_step", "caution"] = "explain"
    text: str = ""
    result_refs: list[str] = Field(default_factory=list)
    metric_ids: list[str] = Field(default_factory=list)


class AnalysisQueryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_ids: list[str]
    thread_id: str | None = None
    period: PeriodModel | None = None
    as_of: str | None = None
    group_by: list[str] = Field(default_factory=list)
    filters: list[dict[str, Any]] = Field(default_factory=list)
    order_by: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[ClaimIn] = Field(default_factory=list)
    limit: int = 20
    # V03 理解卡「比较方式」：业务字段，服务端重新校验（不一致明确拒绝）
    card_kind: str | None = None


class ComparabilityIn(BaseModel):
    """客户端「可比」声明。**服务端不信任该标志**，只按事实重算（M0 C02）。"""

    model_config = ConfigDict(extra="forbid")

    same_scope: bool
    same_metric: bool
    same_snapshot: bool
    complete_periods: bool
    quality_ok: bool


class ChangeSideIn(BaseModel):
    """一期的结构化事实（金额/期间/口径版本/单位/币种）——服务端据此重算。"""

    model_config = ConfigDict(extra="forbid")

    cents: int | None = None
    period: PeriodModel | None = None
    metric_ids: list[str] = Field(default_factory=list)
    group_by: list[str] = Field(default_factory=list)
    filters: list[dict[str, Any]] = Field(default_factory=list)
    as_of: str | None = None
    version: str = ""
    unit: str = ""
    currency: str = ""


class ReferenceLineIn(BaseModel):
    """M2 O01：独立权威对照的一行（参考报表的一格）。"""

    model_config = ConfigDict(extra="forbid")

    metric_id: str
    version: str
    value: int | None = None
    scope: str = "all"
    rule_id: str = ""
    rule_note: str = ""
    document_ref: str = ""


class ReferenceIn(BaseModel):
    """独立权威对照：来源/期间/范围/版本/单位/批次/权限缺一不可。"""

    model_config = ConfigDict(extra="forbid")

    source: str
    period: PeriodModel
    scope: str = "all"
    version: str
    unit: str
    batch: str
    access_scopes: list[str] = Field(default_factory=list)
    lines: list[ReferenceLineIn] = Field(default_factory=list)


class ReconciliationIn(BaseModel):
    """M2 O01 对账入参：主侧由服务端查已发布 DM，参考侧为独立对照。"""

    model_config = ConfigDict(extra="forbid")

    metric_ids: list[str]
    period: PeriodModel
    reference: ReferenceIn
    dimensions: list[str] = Field(default_factory=list)
    filters: list[dict[str, Any]] = Field(default_factory=list)


class SemanticPlanIn(BaseModel):
    """S04 受控语义计划入参（业务意图；不含 SQL/表名）。"""

    model_config = ConfigDict(extra="forbid")

    metric_ids: list[str]
    period: PeriodModel
    dimensions: list[str] = Field(default_factory=list)
    filters: dict[str, str] = Field(default_factory=dict)


class ChangeHintIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # QA 回归（ISSUE-2）：缺 base/current 属业务输入，交给服务层判 not_applicable
    base_cents: int | None = None
    current_cents: int | None = None
    # C02：客户端声明保留做对照，服务端重算结论一律覆盖它
    comparability: ComparabilityIn | None = None
    # natural_month=完整自然月对比（默认）；equal_length=等长窗口
    period_mode: Literal["natural_month", "equal_length"] = "natural_month"
    base: ChangeSideIn | None = None
    current: ChangeSideIn | None = None
    # 口径漂移出路；recompute_* 未实现 → 明确返回不支持
    remedy: Literal["recompute_new", "recompute_old", "annotate"] | None = None


def _side_facts(side: ChangeSideIn | None) -> SideFacts:
    if side is None:
        return SideFacts()
    return SideFacts(
        cents=side.cents,
        period=PeriodSpan.from_dict(side.period.model_dump()) if side.period else None,
        metric_ids=tuple(side.metric_ids),
        group_by=tuple(side.group_by),
        filters=tuple(side.filters),
        as_of=side.as_of or "",
        version=side.version or "",
        unit=side.unit or "",
        currency=side.currency or "",
    )


def _default_catalog_path() -> Path:
    # backend/src/aiyykf/api/analysis.py → demos/aiyykf/assets/catalogs/metrics-v1.yaml
    from ..core.assets import catalog_path

    return catalog_path()


def _err(code: str, message: str, status: int) -> JSONResponse:
    """错误体：code + 安全文案。返回前落服务端日志。"""
    body = {
        "error": {
            "code": code,
            "message": message,
            "trace_id": secrets.token_hex(8),
            "retryable": False,
            "safe_details": {},
        }
    }
    log_error_response(body)
    return JSONResponse(status_code=status, content=body)


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    thread_id: str | None = None
    # 指代消解：最近问答（≤6 轮），注入模型上下文
    history: list[HistoryTurn] = Field(default_factory=list)
    # None (omitted) → follow resolved admin/env config; False → force stub;
    # True → force real (falls back to stub with used_stub_model=true when no key).
    use_real_model: bool | None = None


def _ensure_json_summary(raw: Any) -> str:
    """Return the summary as text that is always valid JSON when it can be.

    The registry already compacts tool results on the value level, so the
    summary should already be parseable. This is the belt-and-braces layer:
    if a summary still arrives cut short (an older registry, a tool that
    returned raw text), the readable fields are salvaged instead of being
    shipped as half a JSON string. A non-JSON summary (an error message)
    is passed through untouched.
    """
    text = str(raw or "")
    if not text.strip():
        return ""
    try:
        json.loads(text)
        return text
    except json.JSONDecodeError:
        pass
    if not is_json_like(text):
        return text
    salvaged = salvage_json(text)
    if not salvaged:
        return text
    return json.dumps(salvaged, ensure_ascii=False)


def _scrub_error(text: Any) -> str:
    """错误文案只留受控信息：文件路径与堆栈一律占位（不泄漏内部细节）。"""
    out = str(text or "")
    out = re.sub(r"[A-Za-z]:[\\/][^\s\"'，。；：）)]*", "[路径已省略]", out)
    out = re.sub(
        r"(?<![\w/])/(?:home|Users|var|tmp|opt|mnt|data|srv|proc|app)/[^\s\"'，。；：）)]*",
        "[路径已省略]",
        out,
    )
    out = re.sub(r"Traceback \(most recent call last\)[\s\S]*", "[堆栈已省略]", out)
    return out


def _converge_summaries(
    final: dict[str, Any], answer_result_id: str
) -> tuple[list[dict[str, Any]], list[str]]:
    """C05/J1：tool_summaries 收敛到单 result_id 载荷（审计值保留）。

    锚点那次（最后一个携带 answer_result_id 的查询）role=answer 且保留
    result_id；其余 role=supporting，result_id 改名 related_result_id（值保留，
    内层 JSON 同步改名）—— 载荷里 `result_id` 键恰好出现一次，
    related_result_ids 去重有序、与 summaries 一一对应不丢 id。
    """
    events = final.get("observations") or final.get("tool_pairs") or []
    items: list[dict[str, Any]] = []
    for o in events:
        if not isinstance(o, dict):
            continue
        items.append(
            {
                "tool": o.get("tool"),
                "status": o.get("status"),
                "summary": _ensure_json_summary(o.get("summary")),
            }
        )
    ids: list[str | None] = []
    for it in items:
        rid = None
        try:
            data = json.loads(it["summary"])
            if isinstance(data, dict) and isinstance(data.get("result_id"), str):
                rid = data["result_id"]
        except (TypeError, ValueError):
            rid = None
        ids.append(rid)
    anchor_index = None
    if answer_result_id:
        for i, rid in enumerate(ids):
            if rid == answer_result_id:
                anchor_index = i
    related: list[str] = []
    for i, it in enumerate(items):
        rid = ids[i]
        if i == anchor_index:
            it["role"] = "answer"
            continue
        it["role"] = "supporting"
        if rid:
            it["related_result_id"] = rid
            try:
                data = json.loads(it["summary"])
                if isinstance(data, dict) and "result_id" in data:
                    it["summary"] = json.dumps(
                        {("related_result_id" if k == "result_id" else k): v for k, v in data.items()},
                        ensure_ascii=False,
                    )
            except (TypeError, ValueError):
                pass
            # 顶层 related 不含锚点自身 id：缓存命中复用同 id 时不新增
            if rid != answer_result_id and rid not in related:
                related.append(rid)
    return items, related


def _tool_summaries(final: dict[str, Any]) -> list[dict[str, Any]]:
    # The graph emits tool events under `observations` only — keep the legacy
    # `tool_pairs` lookup as a tolerated alias but never gate on its presence.
    events = final.get("observations") or final.get("tool_pairs") or []
    return [
        {
            "tool": o.get("tool"),
            "status": o.get("status"),
            # 摘要必须是合法 JSON —— 少了这段截断，前端画布与 few-shot 收割
            # 会各自拿到半截字符串后静默失败（见 aiyykf.agents.summary）。
            # 摘要本身已在 registry 里按值压缩过，这里不再按字符切断。
            "summary": _ensure_json_summary(o.get("summary")),
        }
        for o in events
        if isinstance(o, dict)
    ]


def _result_evidence(result: Any) -> dict[str, Any]:
    """C04：结果证据投影 —— 水位/批次/查询时间 + 期间/限制/口径/单位。

    /query 与 /ask 都投影这一块，不只给 Agent：

    * data_cutoff / last_successful_batch_at 只报有来源的值（manifest/批次），
      无证据如实为 None（unknown）—— 查询时刻绝不冒充水位；
    * 单位/口径是结构化投影，不是模型文本 —— 摘要与回答只解释、不改数字。
    """
    if result is None:
        # 本轮没有受控查询 → 没有证据，全部留 null，不造新鲜度
        return {
            "queried_at": None,
            "data_cutoff": None,
            "last_successful_batch_at": None,
            "period": None,
            "limitations": [],
            "caliber": [],
            "units": {},
            "source_routes": [],
        }
    caliber = [c.model_dump() for c in result.caliber]
    return {
        "queried_at": result.queried_at,
        "data_cutoff": result.data_cutoff,
        "last_successful_batch_at": result.last_successful_batch_at,
        "period": result.period_or_as_of,
        "limitations": list(result.limitations),
        "caliber": caliber,
        "units": {c["metric_id"]: c["unit"] for c in caliber if c.get("unit")},
        "source_routes": list(getattr(result, "source_routes", []) or []),
    }


def _ask_work_package(
    final: dict[str, Any], result: Any, events: list[dict[str, Any]]
) -> dict[str, Any]:
    """V03：/ask 的 WorkPackage 投影。

    S02 语义门（同名歧义/未识别/能力未提供）→ kind=unsupported、只给业务澄清，
    无 facts/图表；否则从真实受控查询结果投影 —— 数字只来自执行层。
    执行摘要 events 只含真实工具事件与耗时，不含模型思维链。
    """
    discovery_status = final.get("discovery_status")
    if discovery_status:
        run_id = getattr(result, "result_id", "") or "clarify-run"
        return {
            "kind": "unsupported",
            "run_id": run_id,
            "filters": {},
            "facts": [],
            "chart": None,
            "limitations": [
                line
                for line in str(final.get("content") or "").splitlines()
                if line.strip()
            ]
            or ["需要业务澄清"],
            "source": {"run_id": run_id},
            "events": [],
        }
    run_id = getattr(result, "result_id", "") or "no-run"
    spec = _harvest_spec(final, getattr(result, "result_id", None)) or {}
    mids = list(spec.get("metric_ids") or [])
    kind = _work_kind(None, spec) if mids else "unsupported"
    units = {
        c.metric_id: getattr(c, "unit", "")
        for c in (getattr(result, "caliber", None) or [])
    }
    facts = []
    if result is not None:
        for mid, val in (result.totals or {}).items():
            if val is None:
                continue
            facts.append(
                {
                    "run_id": run_id,
                    "metric_id": mid,
                    "label": result.metric_definitions.get(mid, mid),
                    "value_cents": int(val),
                    "unit": units.get(mid, ""),
                    "dims": {},
                }
            )
    limitations = list(getattr(result, "limitations", []) or [])
    if result is not None and result.status == "no_data":
        facts = []
        limitations.append("无数据：没有事实数据，不补图表数字")
    mixed = _mixed_unit_note(facts)
    if mixed:
        limitations.append(mixed)
    if kind == "reconcile":
        limitations.append(_RECONCILE_KIND_NOTE)
    return {
        "kind": kind if facts or mids else "unsupported",
        "run_id": run_id,
        "filters": {
            "metric_ids": mids,
            "period": spec.get("period"),
            "group_by": list(spec.get("group_by") or []),
            "filters": list(spec.get("filters") or []),
        },
        "facts": facts,
        "chart": None if mixed or not facts else {
            "run_id": run_id,
            "type": "bar",
            "categories": [f["label"] for f in facts],
            "series": [
                {
                    "name": "值",
                    "unit": next(iter({f["unit"] for f in facts if f["unit"]}), ""),
                    "data": [f["value_cents"] for f in facts],
                }
            ],
        },
        "limitations": limitations,
        "source": {
            "run_id": run_id,
            "queried_at": getattr(result, "queried_at", None),
            "data_cutoff": getattr(result, "data_cutoff", None),
            "last_successful_batch_at": getattr(
                result, "last_successful_batch_at", None
            ),
        },
        "events": events,
    }


def _harvest_spec(final: dict[str, Any], result_id: str | None = None) -> dict[str, Any] | None:
    """从成功 ask 的工具轨迹提取最后一次 query_metrics 的意图参数（few-shot 回收）。"""
    for o in reversed(final.get("observations") or []):
        if not isinstance(o, dict) or o.get("tool") != "query_metrics":
            continue
        if o.get("status") != "ok":
            continue
        try:
            data = json.loads(str(o.get("summary") or ""))
        except json.JSONDecodeError:
            continue
        if result_id is not None and data.get('result_id') != result_id:
            continue
        spec = data.get("spec")
        if isinstance(spec, dict) and spec.get("metric_ids"):
            return spec
    return None


# ---------------------------------------------------------------------------
# V03 WorkPackage 投影：kind/run_id/filters/facts/chart/limitations/source/events
# KPI/图/表/执行摘要共享同一 run_id；无数据/不支持/不可比不补图表数字；
# 执行摘要只投影真实事件与耗时，不输出模型思维链。
# ---------------------------------------------------------------------------

WORK_KINDS = (
    "single",
    "rank",
    "trend",
    "compare",
    "reconcile",
    "definition",
    "unsupported",
)

_RECONCILE_KIND_NOTE = "净额由执行层分别聚合后相减得出，不由模型口算"


def _catalog_cached() -> Any:
    from ..analysis.catalog import ACTIVE_QUERY_CATALOG, load_catalog
    from ..core.assets import catalog_path

    key = str(catalog_path())
    if ACTIVE_QUERY_CATALOG.get() is not None:
        return load_catalog(catalog_path())
    cached = getattr(_catalog_cached, "_cache", None)
    if cached is None or cached[0] != key:
        cached = (key, load_catalog(catalog_path()))
        _catalog_cached._cache = cached
    return cached[1]


def _is_derived_metric(metric_id: str) -> bool:
    """派生/对账类指标：口径公式引用其他指标（如 M03=M01−M02）。"""
    import re as _re

    metric = getattr(_catalog_cached(), "metrics", {}).get(metric_id)
    formula = str(getattr(metric, "formula", "") or "")
    return any(ref != metric_id for ref in _re.findall(r"M\d{2}", formula))


def _validate_card_kind(card_kind: str | None, spec: dict[str, Any]) -> str | None:
    """理解卡的比较方式也走服务端校验：与查询形状不符 → 明确拒绝，不猜。"""
    if card_kind is None:
        return None
    if card_kind not in WORK_KINDS:
        raise ValidationException("UNSUPPORTED_CARD_KIND", f"未知比较方式: {card_kind}")
    mids = spec.get("metric_ids") or []
    group_by = spec.get("group_by") or []
    derived = any(_is_derived_metric(m) for m in mids)
    mismatched = (
        (card_kind == "single" and (group_by or len(mids) != 1))
        or (card_kind == "compare" and len(mids) < 2)
        or (card_kind == "rank" and not group_by)
        or (card_kind == "trend" and not spec.get("period"))
        or (card_kind == "reconcile" and not derived)
    )
    if mismatched:
        raise ValidationException(
            "CARD_KIND_MISMATCH", f"比较方式 {card_kind} 与查询形状不符，请修正业务字段"
        )
    return card_kind


def _work_kind(card_kind: str | None, spec: dict[str, Any]) -> str:
    if card_kind:
        return card_kind
    mids = spec.get("metric_ids") or []
    if any(_is_derived_metric(m) for m in mids):
        return "reconcile"
    if spec.get("group_by"):
        return "rank"
    if len(mids) >= 2:
        return "compare"
    return "single"


def _month_slices(period: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """把期间切成按月分片（左闭右开），最多 12 片 —— 趋势用真实查询拼出。"""
    from datetime import date

    start = date.fromisoformat(str(period["start"])[:10])
    end = date.fromisoformat(str(period["end"])[:10])
    out: list[tuple[str, dict[str, Any]]] = []
    y, m = start.year, start.month
    while date(y, m, 1) < end and len(out) < 12:
        nxt = date(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1)
        s = max(start, date(y, m, 1))
        e = min(end, nxt)
        out.append(
            (
                f"{y:04d}-{m:02d}",
                {**period, "start": s.isoformat(), "end": e.isoformat()},
            )
        )
        y, m = nxt.year, nxt.month
    return out


def _work_facts(result: Any, facts: list[Any]) -> list[dict[str, Any]]:
    units = {c.metric_id: getattr(c, "unit", "") for c in (getattr(result, "caliber", None) or [])}
    run_id = getattr(result, "result_id", "")
    out = []
    for f in facts:
        mid = f.metric_id
        out.append(
            {
                "run_id": run_id,
                "metric_id": mid,
                "label": f.label,
                "value_cents": f.value_cents,
                "unit": units.get(mid, ""),
                "dims": dict(f.dims or {}),
            }
        )
    return out


def _mixed_unit_note(facts: list[dict[str, Any]]) -> str | None:
    units = sorted({f["unit"] for f in facts if f.get("unit")})
    if len(units) > 1:
        return f"混合单位（{'、'.join(units)}）不合并作图，请分开查看"
    return None


def build_analysis_router(store: AccountStore, audit: AuditLog) -> APIRouter:
    router = APIRouter(prefix="/api/analysis", tags=["analysis"])

    def _identity(session: str | None):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        return identity

    def _db_path(request: Request) -> Path:
        path = getattr(request.app.state, "business_db_path", None)
        if not path:
            raise RenderError("DATASET_MISSING", "业务数据集未配置")
        return Path(path)

    @router.post("/query")
    def analysis_query(
        payload: AnalysisQueryIn,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            if "run_analysis" not in identity.capabilities:
                raise AccessDenied("ACCESS_DENIED", "缺少分析能力")

            from ..core.contracts import RequestContext
            if payload.thread_id:
                from ..core.conversation_access import read_conversation
                try:
                    read_conversation(request.app, identity, payload.thread_id, workspace="analysis")
                except KeyError:
                    return _err("NOT_FOUND", "记录不存在", 404)
                except AccessDenied as exc:
                    return _err(exc.code, exc.message, 409)

            # T31: one collector per request; /query runs no model call, so
            # only the SQL stages are populated.
            trace_id = secrets.token_hex(8)
            collector = MetricsCollector(trace_id)
            ctx = RequestContext(
                identity=identity,
                release_id=None,
                trace_id=trace_id,
                budget=policy_budget(),
                metrics=collector,
            )
            turn_started = time.perf_counter()
            card_kind = _validate_card_kind(payload.card_kind, {
                "metric_ids": payload.metric_ids,
                "group_by": payload.group_by,
                "period": payload.period.model_dump() if payload.period else None,
            })
            spec: dict[str, Any] = {
                "metric_ids": payload.metric_ids,
                "group_by": payload.group_by,
                "filters": payload.filters,
                "order_by": payload.order_by,
                "limit": payload.limit,
            }
            if payload.period:
                spec["period"] = payload.period.model_dump()
            if payload.as_of:
                spec["as_of"] = payload.as_of

            from ..core.conversation_access import analysis_dependencies
            db_path = _db_path(request)
            dataset_id = str(getattr(request.app.state, "dataset_id", "unknown"))
            # Execution and saved history must use the same dataset snapshot.
            dependencies = analysis_dependencies(request.app, database_path=db_path, dataset_id=dataset_id)
            q_started = time.perf_counter()
            result = query_metrics(
                spec,
                ctx,
                database_path=db_path,
                dataset_id=dataset_id,
            )
            q_events: list[dict[str, Any]] = [
                {
                    "run_id": result.result_id,
                    "stage": "query_metrics",
                    "duration_ms": round((time.perf_counter() - q_started) * 1000.0, 3),
                }
            ]
            # Build facts from result totals (integer cents)
            # grouped rows → one fact per (dim tuple, metric)，维度进入渲染
            group_rows = getattr(result, "rows", None) or []
            mids = [m for m, v in (result.totals or {}).items() if v is not None]
            metric_alias = {m.lower(): m for m in mids}
            facts = []
            for row in group_rows:
                dims = {
                    k: v
                    for k, v in row.items()
                    if k != "event_count" and k not in metric_alias
                }
                for mid in mids:
                    val = row.get(mid, row.get(mid.lower()))
                    if val is None:
                        continue
                    facts.append(
                        ResultFact(
                            result_id=result.result_id,
                            metric_id=mid,
                            value_cents=int(val),
                            label=result.metric_definitions.get(mid, mid),
                            dims=dims,
                        )
                    )
            if not facts:
                facts = [
                    ResultFact(
                        result_id=result.result_id,
                        metric_id=mid,
                        value_cents=int(val or 0),
                        label=result.metric_definitions.get(mid, mid),
                    )
                    for mid, val in result.totals.items()
                    if val is not None
                ]
            # V03 WorkPackage：kind 服务端校验/推导；facts=真实事实；
            # 图表只从真实数据投影，无数据/混合单位/不支持一律不出图、不补 0。
            work_kind = _work_kind(card_kind, spec)
            work_facts = _work_facts(result, facts)
            work_limits: list[str] = []
            if result.status == "no_data":
                work_facts = []
                work_limits.append("无数据：该期间内没有事实数据，不补图表数字")
            if result.status == "conflict":
                work_limits.append("口径/版本存在冲突，未出结论数字")
            mixed_note = _mixed_unit_note(work_facts)
            if mixed_note:
                work_limits.append(mixed_note)
            work_chart: dict[str, Any] | None = None
            if work_facts and not mixed_note:
                if work_kind == "trend" and payload.period:
                    slices = _month_slices(payload.period.model_dump())
                    series_vals: dict[str, list[Any]] = {}
                    for label, per in slices:
                        s_started = time.perf_counter()
                        sres = query_metrics(
                            {**spec, "period": per},
                            ctx,
                            database_path=db_path,
                            dataset_id=dataset_id,
                        )
                        q_events.append(
                            {
                                "run_id": result.result_id,
                                "stage": f"query_metrics:{label}",
                                "duration_ms": round(
                                    (time.perf_counter() - s_started) * 1000.0, 3
                                ),
                            }
                        )
                        for mid in payload.metric_ids:
                            # 无数据月份留 null —— 不把"没有事实"补成 0
                            series_vals.setdefault(mid, []).append(
                                None
                                if sres.status == "no_data"
                                else sres.totals.get(mid)
                            )
                    if slices:
                        unit_by = {
                            f["metric_id"]: f["unit"] for f in work_facts
                        }
                        work_chart = {
                            "run_id": result.result_id,
                            "type": "line",
                            "categories": [label for label, _ in slices],
                            "series": [
                                {
                                    "name": result.metric_definitions.get(mid, mid),
                                    "unit": unit_by.get(mid, ""),
                                    # 缺失月份留 null —— 不补 0 造假数字
                                    "data": [
                                        int(v) if v is not None else None
                                        for v in series_vals.get(mid, [])
                                    ],
                                }
                                for mid in payload.metric_ids
                            ],
                        }
                elif work_kind in ("rank", "compare"):
                    unit_by = {f["metric_id"]: f["unit"] for f in work_facts}
                    units_used = {u for u in unit_by.values() if u}
                    if len(units_used) <= 1:
                        work_chart = {
                            "run_id": result.result_id,
                            "type": "bar",
                            "categories": [
                                str(f["dims"] or f["label"]) for f in work_facts
                            ],
                            "series": [
                                {
                                    "name": "值",
                                    "unit": next(iter(units_used), ""),
                                    "data": [
                                        f["value_cents"] for f in work_facts
                                    ],
                                }
                            ],
                        }
            if work_kind == "reconcile":
                work_limits.append(_RECONCILE_KIND_NOTE)
            work_package = {
                "kind": work_kind,
                "run_id": result.result_id,
                "filters": {
                    "metric_ids": list(payload.metric_ids),
                    "period": payload.period.model_dump() if payload.period else None,
                    "as_of": payload.as_of,
                    "group_by": list(payload.group_by),
                    "filters": list(payload.filters),
                    "card_kind": card_kind,
                },
                "facts": work_facts,
                "chart": work_chart,
                "limitations": work_limits,
                "source": {
                    "run_id": result.result_id,
                    "queried_at": getattr(result, "queried_at", None),
                    "data_cutoff": getattr(result, "data_cutoff", None),
                    "last_successful_batch_at": getattr(
                        result, "last_successful_batch_at", None
                    ),
                },
                "events": q_events,
            }
            # Claims: auto-bind to this result_id when placeholder "auto"
            claims = [
                ModelClaim(
                    kind=c.kind,
                    text=c.text,
                    result_refs=tuple(
                        result.result_id if r == "auto" else r for r in c.result_refs
                    ),
                    metric_ids=tuple(c.metric_ids),
                )
                for c in payload.claims
            ]
            view = render_analysis(facts, claims, ctx)
            body = {
                "result_id": result.result_id,
                "status": result.status,
                "kpis": view.kpis,
                "table_rows": view.table_rows,
                "chart": view.chart,
                "change_hint": view.change_hint,
                "evidence": view.evidence,
                "display_notes": view.display_notes,
                "model_text_safe": view.model_text_safe,
                "requires_manual_review": view.requires_manual_review,
                "contains_sql": False,
                "totals": result.totals,
                # 2026-10-24 产品裁定：技术核对区展示真实执行 SQL（只读、过守卫）；
                # contains_sql=False 语义不变——模型回答正文仍禁止出现 SQL
                "sql": result.compiled_sql if "view_technical_meta" in identity.capabilities else None,
                # T42b：答案挂上数据产品契约 —— 口径版本 / 质量门禁 / 新鲜度。
                # 模型不会质疑数字，所以契约必须随数字一起给出去。
                "data_products": _products_for(payload.metric_ids, identity),
                # T43：答案挂上需求追溯 —— 这次查询满足了哪条业务需求。
                "requirements": _trace_requirements(payload.metric_ids),
                # T32：答案挂上本次实际生效的口径版本 ——
                # "这个数是哪一版口径算的"必须有据可查。
                "metric_versions": _resolve_metric_versions(payload),
                # T33：答案卡的口径引用 —— 结构化投影，不是模型写的自由文本。
                # 模型可以补充解读，但不能自己描述口径。
                "caliber": [c.model_dump() for c in result.caliber],
                # C04：结果证据（真实水位/批次/查询时间 + 期间/限制/口径/单位）。
                # 无来源的水位字段是 None —— 不拿查询时刻冒充新鲜度。
                "result_evidence": _result_evidence(result),
                "work_package": work_package,
            }
            body["query_spec"] = {"metric_ids": payload.metric_ids,
                "period": result.period_or_as_of if payload.period else None, "as_of": payload.as_of,
                "group_by": payload.group_by, "filters": payload.filters, "limit": payload.limit}
            body["query_spec"]["order_by"] = payload.order_by
            body["answer_result_id"] = result.result_id
            body["state"] = result.status
            body["answer"] = "已按更新后的条件查询，结果如下。"
            body["facts"] = {"result_id": result.result_id, "totals": result.totals,
                "metric_ids": list(result.metric_definitions), "rows": result.rows,
                "period_or_as_of": result.period_or_as_of, "caliber": [c.model_dump() for c in result.caliber],
                "metric_versions": result.metric_versions, "spec": body["query_spec"], "limitations": result.limitations}
            body["history_saved"], body["thread_id"] = False, None
            try:
                from ..core.history_access import ThreadAccess
                body["thread_id"] = request.app.state.conversation_store.append_turn(
                    identity=identity, workspace="analysis", question="、".join(result.metric_definitions.values()) + "条件查询", answer=body["answer"],
                    response=body, access=ThreadAccess(grant_revision=identity.grant_revision,
                        data_scopes=sorted(identity.data_scopes), dependencies_complete=True),
                    turn_id=ctx.trace_id, thread_id=payload.thread_id, dataset_id=result.dataset_id,
                    result_id=result.result_id, dependencies=dependencies)
                body["history_saved"] = True
            except Exception:
                import logging
                logging.getLogger("aiyykf.history").warning("query history save failed", exc_info=True)
            collector.record_total((time.perf_counter() - turn_started) * 1000.0)
            turn_metrics = collector.snapshot()
            audit.record(
                action="analysis.query",
                user_id=identity.user_id,
                trace_id=ctx.trace_id,
                outcome=result.status,
                safe_details={"metrics": payload.metric_ids},
                latency_ms=turn_metrics.total_ms,
                usage=turn_metrics.usage,
            )
            return JSONResponse(status_code=200, content=body)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except ValidationException as exc:
            return _err(exc.code, exc.message, 400)
        except RenderError as exc:
            return _err(exc.code, exc.message, 400)
        except CompileError as exc:
            # QA 回归（ISSUE-1）：坏维度/非法标识等编译拒绝必须 400，不得 500
            return _err(exc.code, exc.message, 400)
        except ExecutionError as exc:
            # 来源漂移/缺视图是「数据契约失效」，不是服务端崩溃。
            status = 409 if exc.code in {"DM_VIEW_DRIFT", "DM_UNAVAILABLE"} else 400
            return _err(exc.code, exc.message, status)

    @router.post("/ask")
    def ask(
        payload: AskIn,
        request: Request,
        gateway: ModelGateway = Depends(get_model_gateway),
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            if "run_analysis" not in identity.capabilities:
                raise AccessDenied("ACCESS_DENIED", "缺少分析能力")

            from ..core.conversation_access import read_conversation, history_messages, analysis_dependencies
            server_history = [h.model_dump() for h in payload.history][-6:]
            if payload.thread_id:
                try:
                    server_history = history_messages(read_conversation(request.app, identity, payload.thread_id, workspace="analysis"))
                except KeyError:
                    return _err("NOT_FOUND", "记录不存在", 404)
                except AccessDenied as exc:
                    return _err(exc.code, exc.message, 409)

            from ..agents.registry import ToolRegistry
            from ..analysis.graph import run_analysis
            from ..analysis.tools import register_analysis_tools
            from ..core.contracts import RequestContext

            # T31: one collector per turn. Bound to the RequestContext so
            # the gateway and the tools report into the same record.
            trace_id = secrets.token_hex(8)
            collector = MetricsCollector(trace_id)
            ctx = RequestContext(
                identity=identity,
                release_id=None,
                trace_id=trace_id,
                budget=policy_budget(),
                metrics=collector,
            )
            turn_started = time.perf_counter()
            if not getattr(request.app.state, 'business_db_path', None):
                return _err('DATASET_MISSING', '尚未导入业务数据，请联系管理员在数据与指标中完成首次导入。', 409)
            db_path = _db_path(request)
            dataset_id = str(getattr(request.app.state, "dataset_id", "unknown"))
            dependencies = analysis_dependencies(request.app, database_path=db_path, dataset_id=dataset_id)
            catalog = None
            try:
                from ..analysis.catalog import load_catalog

                catalog = load_catalog(_default_catalog_path())
            except Exception:
                catalog = None

            registry = ToolRegistry()
            # C04：受控查询结果留在共享 store 里 —— /ask 的证据投影
            # 从这里取（结构化契约），不从模型文本里抠。
            # C05：答案锚点只认**承载答案事实的主查询**（answer_fact_ids），
            # find_metric_periods/compare 的逐期扫描结果不顶替锚点 ——
            # 否则一次 ask 会串出两个 result_id（扫描件 vs 主查询）。
            answer_fact_ids: list[str] = []
            result_store = register_analysis_tools(
                registry,
                ctx=ctx,
                database_path=db_path,
                dataset_id=dataset_id,
                catalog=catalog,
                fact_ids=answer_fact_ids,
            )
            # A8: the external-request cap for this turn (model + embedding).
            from ..core.policy import ExternalRequestBudget

            external_budget = ExternalRequestBudget(
                ctx.budget.max_external_requests_per_turn,
                collector=collector,
                trace_id=ctx.trace_id,
            )

            # P02：网关来自统一入口 Depends(get_model_gateway)；显式
            # use_real_model=False → 强制 offline（环境/配置里有密钥也不联网）。
            if payload.use_real_model is False:
                gateway.force_offline()
            gateway.bind_turn(
                metrics=collector,
                trace_id=ctx.trace_id,
                max_output_tokens=ctx.budget.output_token_reserve,
                request_budget=external_budget,
            )
            # 交付包 V1.1 规则7 + 灰度建议：个人偏好关闭业务推演 → prompt 整块移除推演指令；
            # 未显式设置时按角色取默认（运营/门店岗默认开，分析师/风控类默认关——
            # 演示账号无 roles 字段，按 ops_* 约定判运营岗）
            deduction_enabled = False
            pref_svc = getattr(request.app.state, "preference_service", None)
            if pref_svc is not None:
                try:
                    pv = pref_svc.get_preference(identity, "deduction_enabled")
                    if pv is not None:
                        deduction_enabled = pv.value != "off"
                except Exception:  # noqa: BLE001 — 偏好读取失败不阻塞问答
                    deduction_enabled = False
            from ..core.prompt_assets import render_template, reviewed_fewshot_examples

            # few-shot 飞轮（Vanna/SuperSonic 验证的设计）：问句相似的历史
            # 成功受控查询参数注入 system，模型"抄作业"比自由规划准。
            # K04：auto 收割只进候选，未审核不得注入（M0 先阻断未审注入）。
            fewshot_examples: list[dict[str, Any]] = []
            fewshot_store = getattr(request.app.state, "fewshot_store", None)
            if fewshot_store is not None:
                try:
                    fewshot_examples = reviewed_fewshot_examples(
                        fewshot_store, payload.question, k=3
                    )
                except Exception:  # noqa: BLE001 — 例库故障不阻塞问答
                    fewshot_examples = []
            # K04：意图规划走注册模板（chatbi.intent_planning，单一真源+指纹）
            rendered_prompt = render_template(
                "chatbi.intent_planning", {"deduction_enabled": deduction_enabled}
            )
            system_prompt = rendered_prompt.text
            # P1-6 列级描述管理（Dataherald 设计）：维度业务口径进 prompt
            dim_docs: list[str] = []
            if catalog is not None:
                dim_docs = [
                    f"- {name}（{(meta or {}).get('label', name)}）：{(meta or {}).get('description', '').strip()}"
                    for name, meta in catalog.dimensions.items()
                    if isinstance(meta, dict) and (meta or {}).get("description")
                ]
                if dim_docs:
                    system_prompt += (
                        "\n\n【维度业务口径】\n" + "\n".join(dim_docs)
                    )
            if fewshot_examples:
                ref_lines = "\n".join(
                    f"- 问：{e['question']}\n  查询参数：{json.dumps(e['spec'], ensure_ascii=False)}"
                    for e in fewshot_examples
                )
                system_prompt += (
                    "\n\n【相似问题参考（历史成功受控查询，仅供规划参考；"
                    "必须按当前问题重新规划参数，禁止照搬、禁止编造参考里没有的数据）】\n"
                    f"{ref_lines}"
                )

            # K04：上下文分层组装（可信基础→语义投影→已审例问→历史）。
            # 运行记录只落模板指纹与层数，**不落正文**（正文含用户/文档内容）。
            context_layers = 1  # 可信基础：注册模板
            if dim_docs:
                context_layers += 1  # 语义投影：维度业务口径
            if fewshot_examples:
                context_layers += 1  # 已审例问
            if server_history:
                context_layers += 1  # 历史
            prompt_record = {
                **rendered_prompt.fingerprint(),
                "context_layers": context_layers,
            }

            # S04：graph 语义门 —— 传活动发布包绑定的语义模型
            # （候选未发布不生效：无活动模型 → None，走旧路径）
            release_service = getattr(request.app.state, "release_service", None)
            active_semantic_model = release_service.active_model() if release_service else None
            from ..analysis.request_refusal import request_refusal, region_names, data_request_refusal, business_today
            from ..analysis.nl_period import parse_period
            refusal=request_refusal(payload.question,identity,region_names(db_path),catalog)
            data_preflight = True
            if refusal is None and active_semantic_model is not None:
                from ..core.question_intent import is_personal_amount
                from ..analysis.asset_discovery import discover_assets
                # Resolve ambiguous governed terms before using a catalog metric's coverage.
                if not is_personal_amount(payload.question):
                    discovery = discover_assets(payload.question, ctx, active_semantic_model, catalog=catalog)
                    # Preserve the graph's own clarification and model-binding contract.
                    data_preflight = discovery.status == 'matched'
            if refusal is None and data_preflight:
                refusal = data_request_refusal(payload.question, identity, db_path, catalog, server_history)
            if refusal:
                final={'status':'needs_clarification','content':refusal['answer'],'error_code':refusal['code'],
                    'retryable':False,'observations':[],'facts':{},'discovery_status':'request_refused'}
            else:
                final = run_analysis(
                    gateway,
                    registry,
                    ctx=ctx,
                    question=payload.question,
                    history=server_history,
                    system_prompt=system_prompt,
                    semantic_model=active_semantic_model,
                )
            answer = (
                final.get("display_text")
                or final.get("content")
                or ""
            )
            # C05：同一答案的事实/证据/工作包共享同一锚点结果（one run_id）
            from ..analysis.answer_anchor import select_answer_anchor
            anchor_result = select_answer_anchor(final, result_store, answer_fact_ids,
                payload.question, server_history, catalog)
            # Candidate examples must bind the same query as the displayed result.
            if final.get("status") == "completed" and fewshot_store is not None and anchor_result is not None:
                try:
                    spec = _harvest_spec(final, anchor_result.result_id)
                    if spec:
                        fewshot_store.add(payload.question, spec, source="auto")
                except Exception:
                    pass
            # P7-E fail-loud：任何最终答案为空都必须有稳定错误码 + 可重试，
            # 顶层暴露 error_code/retryable（无论 graph 返回何状态）。
            body_state = final.get("status") or final.get("state") or "completed"
            error_text = _scrub_error(final.get("error"))
            error_code = final.get("error_code")
            retryable = bool(final.get("retryable"))
            if anchor_result is None and result_store and final.get('status') == 'completed':
                body_state = 'ungrounded'
                error_code = 'ANSWER_RESULT_MISMATCH'
                error_text = '本轮查询结果未匹配所问指标或期间，请明确指标和日期后重试。'
                retryable = True
                answer = error_text
                final = {**final, 'facts': {}, 'discovery_status': 'answer_result_mismatch', 'content': error_text}
            if not answer.strip():
                error_code = error_code or (
                    "MODEL_EMPTY_ANSWER"
                    if body_state in ("completed", "running", "empty_answer")
                    else "MODEL_NO_ANSWER"
                )
                retryable = True
                error_text = _scrub_error(error_text) or (
                    f"{error_code}：本次未产出答案；可重试，或换个问法"
                )
            # C05/J1：同一答案的单一结果身份 —— 顶层 answer_result_id，
            # facts/result_evidence/work_package/chart 统一用它；
            # tool_summaries 只保留一个 result_id，其余退居 related_result_id（值保留）。
            answer_result_id = str(getattr(anchor_result, "result_id", "") or "")
            summaries, related_result_ids = _converge_summaries(final, answer_result_id)
            facts_out = dict(final.get("facts") or {}) if anchor_result is not None else {}
            if answer_result_id:
                facts_out["result_id"] = answer_result_id
                facts_out.update(totals=anchor_result.totals, rows=anchor_result.rows,
                    metric_ids=list(anchor_result.metric_definitions), period_or_as_of=anchor_result.period_or_as_of,
                    caliber=[c.model_dump() for c in anchor_result.caliber], metric_versions=anchor_result.metric_versions,
                    limitations=anchor_result.limitations)
            if "view_technical_meta" not in identity.capabilities:
                from ..core.conversations import business_snapshot
                for summary in summaries:
                    try:
                        summary["summary"] = json.dumps(business_snapshot(json.loads(summary["summary"])), ensure_ascii=False)
                    except (ValueError, TypeError):
                        pass
            body = {
                "state": body_state,
                "answer": answer,
                "error": error_text,
                "error_code": error_code,
                "retryable": retryable,
                "answer_result_id": answer_result_id or None,
                "query_spec": _harvest_spec(final, answer_result_id) if answer_result_id else None,
                "related_result_ids": related_result_ids,
                "facts": facts_out,
                "tool_summaries": summaries,
                "contains_sql": False,
                "used_stub_model": False if refusal else gateway.is_stub,
                # P02：执行身份随响应与运行记录给出，real/stub/test-double 不混标
                "execution_kind": 'not_run' if refusal else gateway.execution_kind,
                # K04：模板指纹 + 上下文层数（不落正文）
                "prompt": prompt_record,
                # C04：与 /query 同一块结果证据（水位/批次/查询时间 +
                # 期间/限制/口径/单位）。本轮没跑受控查询 → 全部 null。
                "result_evidence": _result_evidence(anchor_result),
                # V03：WorkPackage —— kind/run_id/filters/facts/chart/limitations/
                # source/events 共享同一 run_id；执行摘要只投影真实事件与耗时。
                "work_package": _ask_work_package(
                    final,
                    anchor_result,
                    [
                        {
                            "run_id": (
                                getattr(anchor_result, "result_id", "")
                                or ctx.trace_id
                            ),
                            "stage": str(o.get("tool") or "step"),
                            "status": o.get("status"),
                            "duration_ms": float(o.get("duration_ms") or 0),
                        }
                        for o in (final.get("observations") or [])
                        if isinstance(o, dict)
                    ],
                ),
            }
            collector.record_total((time.perf_counter() - turn_started) * 1000.0)
            turn_metrics = collector.snapshot()
            audit.record(
                action="analysis.ask",
                user_id=identity.user_id,
                trace_id=ctx.trace_id,
                outcome=body["state"],
                safe_details={
                    "q_len": len(payload.question),
                    "execution_kind": body['execution_kind'],
                    "prompt": prompt_record,
                    "decision": error_code or body_state,
                    "model_requests": int(turn_metrics.model_calls),
                    "result_id": answer_result_id or None,
                    "parsed_period": parse_period(payload.question, business_today()),
                    "tool_steps": [{'tool': str(o.get('tool') or 'step'), 'status': str(o.get('status') or ''),
                        'error_code': o.get('error_code')}
                        for o in (final.get('observations') or []) if isinstance(o, dict)][:20],
                },
                latency_ms=turn_metrics.total_ms,
                usage=turn_metrics.usage,
            )
            # Store the actual answer and structured evidence atomically, never a fabricated replay.
            body["history_saved"] = False
            body["thread_id"] = None
            try:
                from ..core.history_access import ThreadAccess
                body["thread_id"] = request.app.state.conversation_store.append_turn(
                    identity=identity, thread_id=payload.thread_id, turn_id=ctx.trace_id,
                    workspace="analysis",
                    question=payload.question,
                    answer=answer, response=body,
                    access=ThreadAccess(
                        grant_revision=identity.grant_revision, data_scopes=sorted(identity.data_scopes), dependencies_complete=True),
                    result_id=answer_result_id or None,
                    dataset_id=dataset_id,
                    dependencies=dependencies,
                )
                body["history_saved"] = True
            except Exception:
                import logging
                logging.getLogger("aiyykf.history").warning("analysis history save failed", exc_info=True)
            return JSONResponse(status_code=200, content=body)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except RenderError as exc:
            return _err(exc.code, exc.message, 400)

    @router.get("/catalog")
    def catalog(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """指标目录（前端显示中文名）：登录即可读，不含公式与内部字段。"""
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        from ..analysis.catalog import (
            ACTIVE_SCOPE_COLUMN,
            ACTIVE_SCOPE_RULES,
            load_catalog,
            resolve_scope_conditions,
        )

        try:
            cat = load_catalog(_default_catalog_path())
        except Exception as exc:  # noqa: BLE001 — 目录缺失如实报错
            return _err("CATALOG_UNAVAILABLE", f"指标目录不可用: {exc}", 503)
        from ..analysis.capabilities import resolve_capabilities
        try:
            database_path = _db_path(request)
        except RenderError as exc:
            return _err(exc.code, exc.message, 503)
        available = {c.metric_id: c.dimensions for c in resolve_capabilities(
            catalog=cat, database_path=database_path, identity=identity) if c.available}
        release_service = getattr(request.app.state, "release_service", None)
        active_model = release_service.active_model() if release_service else None
        if active_model is not None:
            available = {
                metric_id: tuple(
                    dim
                    for dim in dims
                    if dim in active_model.metric_bindings[metric_id].supported_dimensions
                )
                for metric_id, dims in available.items()
                if metric_id in active_model.metric_bindings
            }
        return JSONResponse(
            status_code=200,
            content={
                "version": cat.version,
                "metrics": [
                    {
                        "metric_id": m.metric_id,
                        "name": m.name,
                        "unit": m.unit,
                        "grain": m.grain,
                        "supported_dimensions": list(available[m.metric_id]),
                    }
                    for m in cat.metrics.values()
                    if m.metric_id in available
                ],
                "dimensions": sorted({d for dims in available.values() for d in dims}),
            },
        )

    @router.get("/context")
    def workspace_context(request: Request, session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        from ..analysis.capabilities import resolve_capabilities
        from ..analysis.catalog import (
            ACTIVE_SCOPE_COLUMN,
            ACTIVE_SCOPE_RULES,
            load_catalog,
            resolve_scope_conditions,
            scope_predicate,
        )
        from ..analysis.executor import _json_value, _open_readonly, _manifest_evidence, _table_columns
        from contextlib import closing
        import sqlite3
        try:
            identity = _identity(session)
            if "run_analysis" not in identity.capabilities or not identity.data_scopes:
                raise AccessDenied("ACCESS_DENIED", "无权查看经营数据")
            path = _db_path(request)
            cat = load_catalog(_default_catalog_path())
            caps = [c for c in resolve_capabilities(catalog=cat, database_path=path, identity=identity) if c.available]
            if not any(c.metric_id == "M01" for c in caps):
                return _err("DATASET_UNAVAILABLE", "当前数据尚未就绪，请联系管理员", 503)
            with closing(_open_readonly(path)) as conn:
                conditions, denied = resolve_scope_conditions(
                    ACTIVE_SCOPE_RULES.get(),
                    identity.data_scopes,
                    default_column=ACTIVE_SCOPE_COLUMN.get(),
                )
                params: dict[str, Any] = {}
                scope_where = scope_predicate(conditions, denied, params)
                where = " WHERE " + scope_where if scope_where else ""
                lo, hi = conn.execute("SELECT MIN(business_date),MAX(business_date) FROM dm_cash" + where, params).fetchone()
                evidence = _manifest_evidence(conn)
                meta: dict[str, Any] = {}
                if getattr(conn, "dialect", "sqlite") == "sqlite":
                    row = conn.execute("SELECT value FROM dataset_manifest WHERE key='meta'").fetchone()
                    meta = json.loads(row[0]) if row else {}
            return JSONResponse({"coverage": {"start": _json_value(lo), "end": _json_value(hi)}, "data_cutoff": evidence.get("data_cutoff"),
                "last_successful_batch_at": evidence.get("last_successful_batch_at"),
                "is_demo": bool(meta.get("template_version")), "scope": sorted(identity.data_scopes)})
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401 if exc.code == "UNAUTHORIZED" else 403)
        except (sqlite3.Error, OSError, ValueError, RenderError):
            return _err("DATASET_UNAVAILABLE", "当前数据尚未就绪，请联系管理员", 503)

    @router.get("/semantic-model")
    def semantic_model_entry(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """受控语义模型入口（S04）：只投影业务语义。

        物理表名与技术 SQL 不进业务响应；候选未发布不生效。
        """
        try:
            _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        service = getattr(request.app.state, "release_service", None)
        model = service.active_model() if service else None
        release = service.active_release() if service else None
        if model is None or release is None:
            return _err(
                "NO_PUBLISHED_MODEL", "尚无已发布的语义模型（候选未发布不生效）", 409
            )
        body = {
            "id": model.id,
            "revision": model.revision,
            "subject": model.subject,
            "release": release.model_dump(),
            "view_refs": list(model.view_refs),
            "metrics": {
                mid: {
                    "operator": b.operator,
                    "unit": b.unit,
                    "grain": b.grain,
                    "time_axis": b.time_axis,
                    "caliber_version": b.caliber_version,
                    "effective_range": list(b.effective_range),
                    "supported_dimensions": list(b.supported_dimensions),
                    "bases": list(b.bases),
                }
                for mid, b in model.metric_bindings.items()
            },
            "dimensions": {
                name: {"column": d.column, "type": d.type}
                for name, d in model.dimensions.items()
            },
            "terms": dict(model.terms),
        }
        return JSONResponse(status_code=200, content=body)

    @router.post("/semantic-plan")
    def semantic_plan(
        payload: SemanticPlanIn,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """受控语义计划执行（S04）：HTTP/MCP/追问/历史/反向找数共用同一执行服务。

        技术 SQL 不进业务响应；错误只给受控错误码。
        """
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            from ..analysis.query_plan import PlanError, build_plan
            from ..core.contracts import RequestContext
            from ..core.policy import policy_budget
            from ..core.releases import ReleaseBlocked

            service = getattr(request.app.state, "release_service", None)
            model = service.active_model() if service else None
            release = service.active_release() if service else None
            if model is None or release is None:
                return _err(
                    "NO_PUBLISHED_MODEL", "尚无已发布的语义模型/发布包", 409
                )
            ctx = RequestContext(
                identity=identity,
                release_id=release.release_id,
                trace_id=secrets.token_hex(8),
                budget=policy_budget(),
            )
            try:
                plan = build_plan(
                    model,
                    metric_ids=payload.metric_ids,
                    period=payload.period.model_dump(),
                    ctx=ctx,
                    release=release,
                    dimensions=payload.dimensions,
                    filters=payload.filters,
                )
                result = service.run(
                    plan,
                    release,
                    identity,
                    database_path=_db_path(request),
                    dataset_id=str(getattr(request.app.state, "dataset_id", "unknown")),
                )
            except PlanError as exc:
                return _err(exc.code, exc.message, 400)
            except ReleaseBlocked as exc:
                return _err(exc.code, exc.message, 409)
            body = {
                "run_id": result.run_id,
                "status": result.status,
                "totals": result.totals,
                "rows": result.rows,
                "limitations": result.limitations,
                "period": result.period_or_as_of,
                "data_cutoff": result.data_cutoff,
                "source_routes": result.source_routes,
                "fingerprints": service.run_fingerprints(result.run_id),
                "model": {"id": model.id, "revision": model.revision},
                "contains_sql": False,
            }
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return JSONResponse(status_code=200, content=body)

    def _ctx_from(identity: Any):
        from ..core.contracts import RequestContext
        from ..core.policy import policy_budget

        return RequestContext(
            identity=identity,
            release_id=None,
            trace_id=secrets.token_hex(8),
            budget=policy_budget(),
        )

    def _primary_run_for(payload: ReconciliationIn, request: Request, identity: Any):
        """主侧运行：只查已发布 DM（受控执行器），差额不接受客户端数字。"""
        from ..analysis.executor import query_metrics
        from ..core.contracts import RequestContext
        from ..core.policy import policy_budget

        ctx = RequestContext(
            identity=identity,
            release_id=None,
            trace_id=secrets.token_hex(8),
            budget=policy_budget(),
        )
        return query_metrics(
            {
                "metric_ids": payload.metric_ids,
                "period": payload.period.model_dump(),
                "group_by": payload.dimensions,
                "filters": payload.filters,
            },
            ctx,
            database_path=_db_path(request),
            dataset_id=str(getattr(request.app.state, "dataset_id", "unknown")),
        )

    def _reference_from(payload: ReferenceIn):
        from ..analysis.reconciliation import ReferenceLine, ReferenceReport

        return ReferenceReport(
            source=payload.source,
            period=(payload.period.start, payload.period.end),
            scope=payload.scope,
            version=payload.version,
            unit=payload.unit,
            batch=payload.batch,
            access_scopes=tuple(payload.access_scopes),
            lines=tuple(
                ReferenceLine(
                    metric_id=line.metric_id,
                    version=line.version,
                    value=line.value,
                    scope=line.scope,
                    rule_id=line.rule_id,
                    rule_note=line.rule_note,
                    document_ref=line.document_ref,
                )
                for line in payload.lines
            ),
        )

    @router.post("/reconciliation")
    def reconciliation(
        payload: ReconciliationIn,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """可比对账（M2 O01，只读）：已发布 DM 运行 × 独立权威对照。

        期间/口径不同拒绝给净差；参考源无权/不全显式拒绝；不落技术 SQL。
        """
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            from ..analysis.executor import ExecutionError
            from ..analysis.query_spec import ValidationException
            from ..analysis.reconciliation import ReconciliationError, reconcile

            try:
                primary = _primary_run_for(payload, request, identity)
                report = reconcile(primary, _reference_from(payload.reference), _ctx_from(identity))
            except ReconciliationError as exc:
                status = 403 if exc.code == "REFERENCE_UNAUTHORIZED" else 400
                return _err(exc.code, exc.message, status)
            except (ValidationException, ExecutionError) as exc:
                return _err(
                    str(getattr(exc, "code", "QUERY_FAILED")),
                    str(getattr(exc, "message", exc)),
                    400,
                )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return JSONResponse(status_code=200, content=report)

    @router.post("/marketing-topic")
    def marketing_topic(
        payload: ReconciliationIn,
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """营销净收款专题（M2 O01，只读）：概览/可比性/统计贡献/差异核对/待核查假设。

        事实/推断/建议分开标；贡献只统计不作因果；无可靠成本不评估投入产出。
        """
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            from ..analysis.executor import ExecutionError
            from ..analysis.query_spec import ValidationException
            from ..analysis.reconciliation import (
                ReconciliationError,
                build_marketing_topic,
            )

            try:
                primary = _primary_run_for(payload, request, identity)
                topic = build_marketing_topic(
                    primary, _reference_from(payload.reference), _ctx_from(identity)
                )
            except ReconciliationError as exc:
                status = 403 if exc.code == "REFERENCE_UNAUTHORIZED" else 400
                return _err(exc.code, exc.message, status)
            except (ValidationException, ExecutionError) as exc:
                return _err(
                    str(getattr(exc, "code", "QUERY_FAILED")),
                    str(getattr(exc, "message", exc)),
                    400,
                )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return JSONResponse(status_code=200, content=topic)

    @router.get("/fewshot")
    def fewshot_list(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """few-shot 例库清单（登录即可读）：问句→受控查询参数，展示自学习飞轮。"""
        try:
            _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        fewshot_store = getattr(request.app.state, "fewshot_store", None)
        if fewshot_store is None:
            return JSONResponse(status_code=200, content={"examples": [], "count": 0})
        return JSONResponse(
            status_code=200,
            content={"examples": fewshot_store.list_mine(), "count": fewshot_store.count()},
        )

    @router.get("/semantic")
    def semantic(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """语义层 API（登录即可读）：指标口径/维度定义可编程消费（对标 Cube 语义层 API 化）。"""
        try:
            _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        from ..analysis.catalog import load_catalog

        try:
            cat = load_catalog(_default_catalog_path())
        except Exception as exc:  # noqa: BLE001
            return _err("CATALOG_UNAVAILABLE", f"指标目录不可用: {exc}", 503)
        return JSONResponse(
            status_code=200,
            content={
                "version": cat.version,
                "metrics": [
                    {
                        "metric_id": m.metric_id,
                        "name": m.name,
                        "unit": m.unit,
                        "grain": m.grain,
                        "formula": m.formula if hasattr(m, "formula") else None,
                        "dimensions": list(m.dimensions),
                    }
                    for m in cat.metrics.values()
                ],
                "dimensions": [
                    {"name": name, **(meta or {})} for name, meta in cat.dimensions.items()
                ],
                # T41: 主题域与归口随语义层一起给出 —— 消费方一次拿到
                # 指标定义 + 业务域结构 + 口径归口。
                "domains": [
                    {
                        "domain": domain,
                        "owner": (cat.domain_owners().get(domain) or {}).get("owner", ""),
                        "steward": (cat.domain_owners().get(domain) or {}).get("steward", ""),
                        "metric_ids": metric_ids,
                    }
                    for domain, metric_ids in cat.domains().items()
                ],
            },
        )

    def _products_for(metric_ids: list[str], identity) -> list[dict]:
        """查出覆盖这些指标的数据产品契约（供 /query 响应挂载）。

        加载失败时返回空列表 —— 数据产品目录不可用不应该让查询挂掉。
        """
        try:
            registry = _data_product_registry()
        except Exception:  # noqa: BLE001
            return []
        return [_product_card(p, identity) for p in registry.for_metrics(metric_ids)]

    def _product_card(product, identity) -> dict:
        """产品卡对外字段：没有技术元数据能力的账号看不到物理落点。

        D0 Task 5：模型/业务方只需要知道「这个数来自哪个已发布 DM 视图」，
        物理表名（serving_table）是内部实现细节，不该出现在业务面的接口里。
        """
        payload = product.summary()
        if "view_technical_meta" not in identity.capabilities:
            payload["serving_table"] = ""
        return payload

    def _product_detail(product, identity) -> dict:
        payload = product.detail()
        if "view_technical_meta" not in identity.capabilities:
            payload["serving_table"] = ""
        return payload

    def _requirement_registry():
        """加载需求单（T43），并校验引用的指标真实存在。

        悬空引用即拒 —— 需求单引用了不存在的指标，是一张自己都对不上的单子。
        """
        from ..analysis.catalog import load_catalog
        from ..core.assets import catalog_path
        from ..core.requirements import load_requirements

        cat = load_catalog(catalog_path())
        return load_requirements(known_metrics=set(cat.metrics), strict=True)

    def _resolve_metric_versions(payload) -> list[dict]:
        """本次查询实际生效的口径版本（metric_id -> semver + 变更说明）。

        解析失败时返回空列表 —— 版本信息缺失不应该让查询挂掉。
        """
        try:
            from ..analysis.catalog import load_catalog
            from ..core.assets import catalog_path

            cat = load_catalog(catalog_path())
        except Exception:  # noqa: BLE001
            return []
        from datetime import date

        period = getattr(payload, "period", None)
        as_of_text = getattr(payload, "as_of", None)
        if not as_of_text and period is not None:
            as_of_text = period.start
        try:
            as_of = date.fromisoformat(str(as_of_text)[:10]) if as_of_text else date.today()
        except ValueError:
            as_of = date.today()
        out: list[dict] = []
        for mid in payload.metric_ids:
            metric = cat.metrics.get(mid)
            if metric is None or not metric.versions:
                continue
            try:
                version = cat.version_at(mid, as_of)
            except Exception:  # noqa: BLE001
                continue
            change = version.change_log[-1] if version.change_log else None
            out.append(
                {
                    "metric_id": mid,
                    "metric_name": metric.name,
                    "semver": version.semver,
                    "status": version.status,
                    "valid_from": version.valid_from.isoformat(),
                    "valid_to": version.valid_to.isoformat() if version.valid_to else None,
                    "definition": version.definition,
                    "change_reason": change.reason if change else "",
                    "approved_by": change.approved_by if change else "",
                }
            )
        # T33: 口径卡与 metric_versions 字段必须一致 —— 用 dict，
        # 与 AnalysisResult.metric_versions 的形状对齐。
        return {item["metric_id"]: item["semver"] for item in out}

    def _trace_requirements(metric_ids: list[str]) -> list[dict]:
        """查出这次查询满足哪些需求（含覆盖率）。

        加载失败时返回空列表 —— 需求目录不可用不应该让查询挂掉。
        """
        try:
            registry = _requirement_registry()
        except Exception:  # noqa: BLE001
            return []
        return registry.coverage(metric_ids)

    def _data_product_registry():
        """加载数据产品卡（T42b），并校验引用的指标与规则编号都真实存在。

        悬空引用即拒 —— 一张引用了不存在的指标或规则的卡，是一张会骗人的契约，
        比没有契约更糟。
        """
        from ..analysis.catalog import load_catalog
        from ..core.assets import catalog_path
        from ..core.data_products import load_data_products
        from ..data.quality import load_quality_rules

        cat = load_catalog(catalog_path())
        rules = load_quality_rules()
        # T32: 契约里写的口径版本必须是真实发布过的某一版 ——
        # 一张承诺了不存在版本的卡，比没有卡更糟。
        known_versions = {
            v.semver for m in cat.metrics.values() for v in m.versions
        }
        # T32: 指标 → 它实际服务的口径版本集合。
        # 契约漏声明版本就是骗下游，必须挡住。
        metric_versions = {
            mid: {v.semver for v in m.versions} for mid, m in cat.metrics.items()
        }
        return load_data_products(
            known_metrics=set(cat.metrics),
            known_rules=set(rules.rules),
            known_versions=known_versions,
            metric_versions=metric_versions,
            strict=True,
        )

    @router.post("/caliber/drift-check")
    def caliber_drift_check(
        payload: dict[str, Any],
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """跨期口径漂移检查（T32）。

        两期对比跨越口径变更点时，必须先给警告与三选一处理方式，
        **不允许直接给出两个裸数字** —— 那是最贵的一种错。
        """
        try:
            _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        from ..analysis.catalog import load_catalog
        from ..analysis.drift import check_drift

        metric_id = str(payload.get("metric_id") or "").strip()
        periods = payload.get("periods") or []
        if not metric_id:
            return _err("BAD_REQUEST", "缺少 metric_id", 400)
        if not isinstance(periods, list) or not periods:
            return _err("BAD_REQUEST", "periods 至少要有一项 {start, end}", 400)
        try:
            cat = load_catalog(_default_catalog_path())
        except Exception as exc:  # noqa: BLE001
            return _err("CATALOG_UNAVAILABLE", f"指标目录不可用: {exc}", 503)
        if metric_id not in cat.metrics:
            return _err("UNSUPPORTED_METRIC", f"未知指标: {metric_id}", 404)
        m = cat.get(metric_id)

        from datetime import date

        resolved: list[tuple[Any, date, date]] = []
        spans: list[tuple[date, date]] = []
        try:
            for period in periods:
                start = date.fromisoformat(str(period.get("start")))
                end = date.fromisoformat(str(period.get("end")))
                version = cat.version_at(metric_id, start)
                resolved.append((version, start, end))
                spans.append((start, end))
        except ValueError as exc:
            return _err("BAD_REQUEST", f"期间日期不合法: {exc}", 400)
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "code", "CALIBER_INVALID")
            return _err(code, str(exc), 400)

        warning = check_drift(metric_id, spans, resolved, metric_name=m.name)
        if warning is None:
            return JSONResponse(
                status_code=200,
                content=
                {
                    "metric_id": metric_id,
                    "drift": False,
                    "versions": [
                        {"semver": v.semver, "period_start": s.isoformat(), "period_end": e.isoformat()}
                        for v, s, e in resolved
                    ],
                    "comparable": True,
                },
            )
        return JSONResponse(
            status_code=200,
            content=
            {
                "metric_id": metric_id,
                "drift": True,
                "comparable": False,
                "warning": warning.summary(),
            },
        )

    @router.get("/semantic/versions")
    def semantic_versions(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """指标口径版本链（T32）：每个指标有哪几版口径、什么时候生效、谁批的。

        这条端点回答的是「这个数是哪一版口径算的、变了为什么、谁拍板」。
        """
        try:
            _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        from ..analysis.catalog import load_catalog

        try:
            cat = load_catalog(_default_catalog_path())
        except Exception as exc:  # noqa: BLE001
            return _err("CATALOG_UNAVAILABLE", f"指标目录不可用: {exc}", 503)
        metrics = []
        for mid, m in cat.metrics.items():
            versions = [v.summary() for v in m.versions]
            metrics.append(
                {
                    "metric_id": mid,
                    "name": m.name,
                    "version_count": len(versions),
                    "versions": versions,
                }
            )
        return JSONResponse(
            status_code=200,
            content=
            {
                "version": cat.version,
                "metric_count": len(cat.metrics),
                "versioned_metrics": sum(1 for m in cat.metrics.values() if len(m.versions) > 1),
                "metrics": metrics,
            },
        )

    @router.get("/semantic/quality-rules")
    def semantic_quality_rules(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """数据标准与质量规则库（T42）：规则编号 / 级别 / 理由。

        这一层回答的是「凭什么说这个数可信」。
        规则有编号才可被引用，有级别才谈得上门禁，有理由才解释得了
        「候选为什么被激活拦住」。
        """
        try:
            _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        from ..data.quality import load_quality_rules

        try:
            library = load_quality_rules()
        except Exception as exc:  # noqa: BLE001
            return _err("STANDARDS_UNAVAILABLE", f"规则库不可用: {exc}", 503)

        return JSONResponse(
            status_code=200,
            content=
            {
                "version": library.version,
                "updated_at": library.updated_at,
                "standards": [
                    {
                        "code": s.code,
                        "name": s.name,
                        "domain": s.domain,
                        "rule": s.rule,
                        "applies_to": list(s.applies_to),
                        "severity": s.severity,
                        "rationale": s.rationale,
                    }
                    for s in library.standards.values()
                ],
                "rules": [
                    {
                        "code": r.code,
                        "name": r.name,
                        "category": r.category,
                        "severity": r.severity,
                        "expression": r.expression,
                        "rationale": r.rationale,
                        "on_fail": r.on_fail,
                        "blocks_activation": r.blocks_activation,
                    }
                    for r in library.rules.values()
                ],
                "severity_counts": {
                    level: len(items) for level, items in library.by_severity().items()
                },
            },
        )

    @router.get("/semantic/requirements")
    def semantic_requirements(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """需求单与验收视图（T43）：哪些需求已验证、哪些还待验证。

        这一层让 demo 有"项目"的形态而不只是"产品"的形态 ——
        需求单、提出人、交付责任人、验收项与证据都在。
        """
        try:
            _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        try:
            registry = _requirement_registry()
        except Exception as exc:  # noqa: BLE001
            return _err("REQUIREMENTS_UNAVAILABLE", f"需求目录不可用: {exc}", 503)
        return JSONResponse(
            status_code=200,
            content=
            {
                "version": registry.version,
                "updated_at": registry.updated_at,
                "summary": registry.verification_summary(),
                "requirements": [r.summary() for r in registry.requirements.values()],
            },
        )

    @router.get("/semantic/requirements/{requirement_id}")
    def semantic_requirement_detail(
        requirement_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """单条需求单（含验收项与证据）。"""
        try:
            _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        try:
            registry = _requirement_registry()
        except Exception as exc:  # noqa: BLE001
            return _err("REQUIREMENTS_UNAVAILABLE", f"需求目录不可用: {exc}", 503)
        requirement = registry.get(requirement_id)
        if requirement is None:
            return _err("NOT_FOUND", f"需求单不存在: {requirement_id}", 404)
        return JSONResponse(status_code=200, content=requirement.detail())

    @router.get("/semantic/products")
    def semantic_products(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """数据产品列表（T42b）：AI 应用与数仓之间的契约清单。

        每张卡回答三件事：口径哪一版、质量过了哪些门禁、数据多新鲜。
        """
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        try:
            registry = _data_product_registry()
        except Exception as exc:  # noqa: BLE001
            return _err("DATA_PRODUCTS_UNAVAILABLE", f"数据产品目录不可用: {exc}", 503)
        return JSONResponse(
            status_code=200,
            content=
            {
                "version": registry.version,
                "updated_at": registry.updated_at,
                "count": len(registry.products),
                "products": [
                    _product_card(p, identity) for p in registry.products.values()
                ],
            },
        )

    @router.get("/semantic/products/{product_id}")
    def semantic_product_detail(
        product_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """单张数据产品卡（含完整契约与 SLA）。"""
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        try:
            registry = _data_product_registry()
        except Exception as exc:  # noqa: BLE001
            return _err("DATA_PRODUCTS_UNAVAILABLE", f"数据产品目录不可用: {exc}", 503)
        product = registry.get(product_id)
        if product is None:
            return _err("NOT_FOUND", f"数据产品不存在: {product_id}", 404)
        return JSONResponse(
            status_code=200, content=_product_detail(product, identity)
        )

    @router.get("/semantic/domains")
    def semantic_domains(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """主题域视图（T41）：先划业务域，再问数。

        这是"需求沟通时先划域"的习惯的可编程版本：
        每个域带归口责任人与审批人，域下列出该域的指标与口径卡摘要。
        """
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        from ..analysis.catalog import load_catalog

        try:
            cat = load_catalog(_default_catalog_path())
        except Exception as exc:  # noqa: BLE001
            return _err("CATALOG_UNAVAILABLE", f"指标目录不可用: {exc}", 503)

        from ..analysis.capabilities import resolve_capabilities
        try:
            database_path = _db_path(request)
        except RenderError as exc:
            return _err(exc.code, exc.message, 503)
        available = {c.metric_id for c in resolve_capabilities(
            catalog=cat, database_path=database_path, identity=identity) if c.available}
        owners = cat.domain_owners()
        domains = []
        for domain, metric_ids in cat.domains().items():
            gov = owners.get(domain) or {}
            metrics = []
            for mid in metric_ids:
                if mid not in available:
                    continue
                m = cat.get(mid)
                metrics.append(
                    {
                        "metric_id": m.metric_id,
                        "name": m.name,
                        "unit": m.unit,
                        "grain": m.grain,
                        "formula": m.formula,
                        "business_definition": m.business_definition,
                        "owner": m.owner,
                        "steward": m.steward,
                        "caliber": (
                            {
                                "definition": m.caliber.definition,
                                "includes": list(m.caliber.includes),
                                "excludes": list(m.caliber.excludes),
                                "unit": m.caliber.unit,
                                "grain_note": m.caliber.grain_note,
                                "dedup_rule": m.caliber.dedup_rule,
                            }
                            if m.caliber
                            else None
                        ),
                        "lineage": (
                            {
                                "source_tables": list(m.lineage.source_tables),
                                "fact_table": m.lineage.fact_table,
                                "serving_table": m.lineage.serving_table,
                            }
                            if m.lineage and "view_technical_meta" in identity.capabilities
                            else None
                        ),
                        "upstream_systems": list(m.upstream_systems),
                        "refresh": m.refresh,
                    }
                )
            if not metrics:
                continue
            domains.append(
                {
                    "domain": domain,
                    "owner": gov.get("owner", ""),
                    "steward": gov.get("steward", ""),
                    "metric_count": len(metrics),
                    "metrics": metrics,
                }
            )
        return JSONResponse(
            status_code=200,
            content=
            {
                "version": cat.version,
                "domains": domains,
                "metric_count": len(available),
            },
        )

    @router.post("/change-hint")
    def change_hint(
        payload: ChangeHintIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            sess = store.get_session(session)
            if (
                not sess
                or not x_csrf_token
                or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
            ):
                raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
            if "run_analysis" not in identity.capabilities:
                raise AccessDenied("ACCESS_DENIED", "缺少分析能力")
            # C02：**服务端重算可比性** —— 请求里的 comparability 只是
            # 客户端声明，一律不信任；缺事实则 fail-closed 判不可比。
            comparability = recheck_comparability(
                payload.period_mode,
                _side_facts(payload.base),
                _side_facts(payload.current),
            )
            base_cents = (
                payload.base_cents
                if payload.base_cents is not None
                else (payload.base.cents if payload.base else None)
            )
            current_cents = (
                payload.current_cents
                if payload.current_cents is not None
                else (payload.current.cents if payload.current else None)
            )
            hint = evaluate_change(
                base_cents,
                current_cents,
                comparability,
                remedy=payload.remedy or "",
            )
            return JSONResponse(status_code=200, content=hint.as_dict())
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except ComparabilityError as exc:
            # 混合单位/币种、非法期间模式等 —— 显式拒绝（400），不给结论
            return _err(exc.code, exc.message, 400)

    return router
