"""Public contracts and business projection (T02)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .identity import Identity
from .settings import Budget


RunStateLiteral = Literal[
    "running",
    "needs_clarification",
    "completed",
    # A13: the answer stated a business number with no query behind it.
    # The number is refused rather than returned.
    "ungrounded",
    # A15: the provider stopped at the token cap — the answer is half
    # an answer. Refused rather than returned as if it were complete.
    "truncated",    "denied",
    "budget_exceeded",
    "failed",
    "cancelled",
    "interrupted",
    "stale",
]


class RequestContext(BaseModel):
    """Per-request authorization + budget. Snapshot does not grant rights."""

    model_config = ConfigDict(extra="forbid")

    identity: Identity
    release_id: str | None = None
    trace_id: str
    deadline: float | None = None
    budget: Budget = Field(default_factory=Budget)
    # T31: per-turn latency/usage collector. Typed as Any so this contract
    # stays importable without the metrics module, and excluded from
    # serialization so it never leaks into API payloads or logs.
    metrics: Any = Field(default=None, exclude=True)


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    trace_id: str
    retryable: bool = False
    safe_details: dict[str, Any] = Field(default_factory=dict)


class RunView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    thread_id: str | None = None
    workspace: Literal["analysis", "knowledge"]
    state: RunStateLiteral
    current_action: str | None = None
    result_id: str | None = None
    release_id: str | None = None
    trace_id: str
    revision: int = 1


class CaliberCitation(BaseModel):
    """One metric`s caliber, cited on the answer card (T33).

    The point of this model: the caliber statement on the card is a
    **structured projection of the catalog**, not free text written by a model.
    A model never challenges a number it was handed, so the caliber has to
    come from the data side, with its version attached.

    Every field carries a default so existing construction paths keep working.
    """

    model_config = ConfigDict(extra="forbid")

    metric_id: str
    name: str = ""
    semver: str = ""
    definition: str = ""
    includes: list[str] = Field(default_factory=list)
    excludes: list[str] = Field(default_factory=list)
    unit: str = ""
    grain_note: str = ""
    valid_from: str = ""
    valid_to: str | None = None
    change_reason: str = ""
    approved_by: str = ""
    source_version: str = ""
    calculation_basis: Literal["unspecified", "current_uniform"] = "unspecified"
    effective_dates_role: Literal["unspecified", "governance_record"] = "unspecified"


class AnalysisResult(BaseModel):
    """Business analysis result. Technical fields live only server-side."""

    model_config = ConfigDict(extra="forbid")

    result_id: str
    run_id: str
    query_hash: str
    dataset_id: str
    catalog_version: str
    metric_definitions: dict[str, str]
    rows: list[dict[str, Any]]
    totals: dict[str, Any]
    period_or_as_of: dict[str, Any]
    scope_summary: str
    # C04: 真实水位语义 —— data_cutoff/last_successful_batch_at 只能来自
    # 数据侧证据（数据集 manifest / 批次记录）。没有来源就是 None（unknown），
    # 绝不用查询当前时刻冒充（假新鲜比不新鲜更危险）。queried_at 是
    # 「什么时候问的」，如实记录查询时刻，它不是水位。三个字段都带默认值，
    # 旧构造路径不变（extra=forbid 不破）。
    queried_at: str | None = None
    data_cutoff: str | None = None
    last_successful_batch_at: str | None = None
    status: Literal["completed", "no_data", "insufficient_evidence", "conflict"]
    limitations: list[str] = Field(default_factory=list)
    record_refs: list[str] = Field(default_factory=list)
    # T33: 口径版本与口径引用（都带默认值，旧构造路径不变）
    metric_versions: dict[str, str] = Field(default_factory=dict)
    caliber: list[CaliberCitation] = Field(default_factory=list)
    # internal technical fields — stripped before business projection
    compiled_sql: str | None = None
    sql_params: dict[str, Any] | None = None
    system_prompt: str | None = None
    source_routes: list[dict[str, str]] = Field(default_factory=list)


_BUSINESS_RESULT_FIELDS = (
    "result_id",
    "run_id",
    "query_hash",
    "dataset_id",
    "catalog_version",
    "metric_definitions",
    "rows",
    "totals",
    "period_or_as_of",
    "scope_summary",
    # C04: 水位/批次证据属于业务字段 —— 「这个数到什么时候为止」
    # 是业务问题，不是技术细节；无来源时如实为 null。
    "queried_at",
    "data_cutoff",
    "last_successful_batch_at",
    "status",
    "limitations",
    "record_refs",
    # T33: 口径卡属于业务字段 —— 业务角色也要能看见"这个数是怎么算的"
    "metric_versions",
    "caliber",
)


def project_business_result(result: AnalysisResult, identity: Identity) -> dict[str, Any]:
    """Strip technical fields for ordinary business readers."""
    data = result.model_dump()
    projected = {k: data[k] for k in _BUSINESS_RESULT_FIELDS if k in data}
    # Technical roles may see a SQL hint only when explicitly granted.
    if "view_technical_meta" in identity.capabilities:
        projected["compiled_sql"] = data.get("compiled_sql")
    return projected
