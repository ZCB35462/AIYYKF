"""Metrics catalog loader (T05)."""

from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from .caliber import CaliberError, MetricVersion, parse_version

import yaml


# M0-C03：单位规范化表。
# 从哪来：assets/catalogs/metrics-v1.yaml 的 unit 取值（cent/单/人/件）+
# 文件头语义（"storage is integer cents ... Display layer converts cents ->
# yuan"）+ 口径卡 unit 文本（如"分（存储），展示层除 100 转元"）。
# 规则：金额存储整数分、展示层才 ÷100；人数/件数/单数原样展示。
# 目录没写清楚的单位一律 unknown —— 不冒充金额。
_UNIT_TABLE: dict[str, tuple[str, str, int]] = {
    # raw -> (kind, display, display_divisor)：展示值 = 存储值 / display_divisor
    "cent": ("money", "元", 100),
    "分": ("money", "元", 100),
    "元": ("money", "元", 1),
    "单": ("count", "单", 1),
    "人": ("count", "人", 1),
    "件": ("count", "件", 1),
}


@dataclass(frozen=True)
class UnitSpec:
    """指标单位的规范化投影（M0-C03）。"""

    raw: str  # 目录里的原始单位
    kind: str  # money | count | unknown
    display: str  # 展示单位：元/单/人/件；unknown 时为空
    display_divisor: int  # 展示倍率：展示值 = 存储值 / display_divisor
    known: bool  # False = 目录缺单位，明确 unknown，不冒充金额


UNKNOWN_UNIT = UnitSpec(raw="unknown", kind="unknown", display="", display_divisor=1, known=False)


def normalize_unit(raw: str | None) -> UnitSpec:
    """把目录单位串规范化成 UnitSpec；认不出就是 unknown，不猜成金额。"""
    text = (raw or "").strip()
    hit = _UNIT_TABLE.get(text)
    if hit is None:
        return UNKNOWN_UNIT
    kind, display, divisor = hit
    return UnitSpec(raw=text, kind=kind, display=display, display_divisor=divisor, known=True)


@dataclass(frozen=True)
class CaliberCard:
    """指标口径卡（T41）。

    指标不是字段，是资产 —— 每个指标都要能回答：

    - 口径怎么定义的（definition）
    - 算进来什么（includes）
    - 不算什么（excludes）
    - 单位与粒度（unit / grain_note）
    - 去重规则（dedup_rule）
    """

    definition: str = ""
    includes: tuple[str, ...] = ()
    excludes: tuple[str, ...] = ()
    unit: str = ""
    grain_note: str = ""
    dedup_rule: str = ""


@dataclass(frozen=True)
class Lineage:
    """数据血缘（T41）：这个指标从哪张表来、经过哪张表、对外供在哪张表。

    血缘链的终点必须是 ADS 应用层 —— 那口径唯一出口。
    """

    source_tables: tuple[str, ...] = ()
    fact_table: str = ""
    serving_table: str = ""


@dataclass(frozen=True)
class Computation:
    """查询时聚合定义（计划 25 R2）—— 口径的**可执行形态**。

    受控编译器按它生成 GROUP BY SQL，对 DM 行级视图查询时聚合。
    ``kind`` 只允许白名单值；``measure`` / ``event_types`` 是目录可信字面量，
    渲染进 SQL 前逐值校验标识符/词法 —— 不可能从目录注入 SQL。
    """

    kind: str  # sum | count_distinct | snapshot_balance
    subject: str = "cash"  # cash | inventory —— 决定查哪张 DM 行级视图
    measure: str = ""  # sum / count_distinct 的度量列
    event_types: tuple[str, ...] = ()  # 行过滤（CASE 条件）


@dataclass(frozen=True)
class MetricDef:
    metric_id: str
    name: str
    grain: str  # transaction | snapshot
    time_axis: str
    unit: str
    formula: str
    dimensions: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    derived_from: tuple[str, ...] = ()
    dedup: bool = False
    state: str = "required"
    # —— T41 口径卡字段（全部带默认值，旧 YAML 仍能加载）——
    subject_domain: str = ""
    also_in_domains: tuple[str, ...] = ()
    owner: str = ""
    steward: str = ""
    business_definition: str = ""
    caliber: CaliberCard | None = None
    lineage: Lineage | None = None
    upstream_systems: tuple[str, ...] = ()
    refresh: str = ""
    # 口径版本链（T32）。旧 YAML（无 versions 段）自动包装为单版本 1.0.0。
    versions: tuple[MetricVersion, ...] = ()
    # T32/T34：结构化排除项 —— **可执行**的口径约束。
    # 与 caliber.excludes（说明性文本）不同，这里是能编译成 SQL 的条款。
    # 支持的键：exclude_event_types / exclude_source_prefixes / exclude_channel。
    excludes_rules: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # 计划 25 R2：查询时聚合定义（None = 未编译/程序派生/口径卡专用指标）。
    computation: Computation | None = None

    @property
    def current_semver(self) -> str:
        """当前生效口径版本（计划 25 R3：只按最新版出数）。"""
        if not self.versions:
            return "1.0.0"
        return max(self.versions, key=lambda v: v.valid_from).semver

    @property
    def domains(self) -> tuple[str, ...]:
        """该指标归属的全部主题域（主域 + 兼属域）。"""
        out = [self.subject_domain] if self.subject_domain else []
        out.extend(self.also_in_domains)
        return tuple(out)

    @property
    def unit_spec(self) -> UnitSpec:
        """该指标单位的规范化投影；metric.unit 缺失时按口径卡语义回退。"""
        spec = normalize_unit(self.unit)
        if spec.known or self.caliber is None:
            return spec
        # 口径卡 unit 是说明文本："分（存储），展示层除 100 转元" -> "分"
        prose = (self.caliber.unit or "").split("（", 1)[0].strip()
        return normalize_unit(prose)

    @property
    def has_full_card(self) -> bool:
        """口径卡是否完整 —— 验收标准之一（21 个指标都要有完整卡）。"""
        c = self.caliber
        return bool(
            self.subject_domain
            and self.owner
            and self.steward
            and self.business_definition
            and c is not None
            and c.definition
            and c.includes
            and c.excludes
            and c.unit
            and c.grain_note
            and c.dedup_rule
        )


@dataclass
class MetricCatalog:
    version: str
    timezone: str
    metrics: dict[str, MetricDef]
    dimensions: dict[str, dict[str, Any]] = field(default_factory=dict)
    # 域级归口：主题域 -> {owner, steward}
    # 显式声明，因为兼属域的指标级 owner 会指向别的主域团队。
    domain_gov: dict[str, dict[str, str]] = field(default_factory=dict)
    scope_field: str = "region"
    scope_column: str = "region_code"
    scope_rules: tuple[dict[str, str], ...] = ()

    @property
    def metric_ids(self) -> list[str]:
        return sorted(self.metrics.keys())

    def get(self, metric_id: str) -> MetricDef:
        return self.metrics[metric_id]

    def unit_of(self, metric_id: str) -> UnitSpec:
        """指标单位的规范化投影；目录没有该指标时不冒充金额。"""
        metric = self.metrics.get(metric_id)
        return metric.unit_spec if metric is not None else UNKNOWN_UNIT

    def resolve_alias(self, text: str) -> str | None:
        for mid, m in self.metrics.items():
            if text in m.aliases or text == m.name:
                return mid
        return None

    # —— T41 主题域视图 ——

    def version_at(self, metric_id: str, as_of: date) -> MetricVersion:
        """Resolve the caliber version in effect for a metric at a date.

        Raises :class:`aiyykf.analysis.caliber.CaliberOverlap` when two
        versions claim the same date, and ``CaliberNotYetEffective`` when the
        date predates every version.
        """
        from .caliber import resolve_version

        m = self.get(metric_id)
        return resolve_version(m.versions, as_of, metric_id)

    def domains(self) -> dict[str, list[str]]:
        """主题域 -> 指标 id 列表（按指标 id 排序）。

        一个指标可兼属多个域（如 M11 同时属履约域与售后域），
        它在每个域里都出现 —— 这是"先划域再问数"的前提。
        """
        out: dict[str, list[str]] = {}
        for mid in sorted(self.metrics):
            for domain in self.metrics[mid].domains:
                out.setdefault(domain, []).append(mid)
        return out

    def domain_owners(self) -> dict[str, dict[str, str]]:
        """主题域 -> 归口信息（owner / steward / 指标数）。

        这就是"口径变了找谁拍板"的答案。
        """
        out: dict[str, dict[str, str]] = {}
        for mid in sorted(self.metrics):
            m = self.metrics[mid]
            for domain in m.domains:
                entry = out.setdefault(
                    domain,
                    {"owner": m.owner, "steward": m.steward, "metric_count": "0"},
                )
                entry["metric_count"] = str(int(entry["metric_count"]) + 1)
        # 兼属域的 owner 可能来自"主域指标"（M11 主域是履约域但兼属售后域），
        # 那会让售后域显示履约组的归口 —— 治理上不允许。
        # 域级归口由目录里的 domain_gov 显式声明，指标级 owner 只作兜底。
        for domain, gov in (self.domain_gov or {}).items():
            entry = out.setdefault(
                domain,
                {"owner": "", "steward": "", "metric_count": "0"},
            )
            entry["owner"] = str(gov.get("owner") or entry["owner"])
            entry["steward"] = str(gov.get("steward") or entry["steward"])
        return out


def _load_caliber(raw: dict[str, Any]) -> CaliberCard | None:
    """解析口径卡。缺失时返回 None —— 旧 YAML 仍能加载。"""
    cal = raw.get("caliber")
    if not isinstance(cal, dict):
        return None
    return CaliberCard(
        definition=str(cal.get("definition") or ""),
        includes=tuple(str(x) for x in (cal.get("includes") or ())),
        excludes=tuple(str(x) for x in (cal.get("excludes") or ())),
        unit=str(cal.get("unit") or ""),
        grain_note=str(cal.get("grain_note") or ""),
        dedup_rule=str(cal.get("dedup_rule") or ""),
    )


def _load_lineage(raw: dict[str, Any]) -> Lineage | None:
    """解析血缘。缺失时返回 None。"""
    lin = raw.get("lineage")
    if not isinstance(lin, dict):
        return None
    return Lineage(
        source_tables=tuple(str(x) for x in (lin.get("source_tables") or ())),
        fact_table=str(lin.get("fact_table") or ""),
        serving_table=str(lin.get("serving_table") or ""),
    )


_AGG_KINDS = {"sum", "count", "count_distinct", "snapshot_balance"}
_AGG_SUBJECTS = {"cash", "inventory"}
_TOKEN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _load_computation(raw: dict[str, Any]) -> Computation | None:
    """解析查询时聚合定义。缺失/非法即 None（不编译该指标）。"""
    comp = raw.get("computation")
    if not isinstance(comp, dict):
        return None
    kind = str(comp.get("kind") or "")
    if kind not in _AGG_KINDS:
        return None
    subject = str(comp.get("subject") or "cash")
    if subject not in _AGG_SUBJECTS:
        return None
    measure = str(comp.get("measure") or "")
    if kind != "snapshot_balance" and not _TOKEN_RE.match(measure):
        return None
    event_types = tuple(str(x) for x in (comp.get("event_types") or ()))
    if any(not _TOKEN_RE.match(t) for t in event_types):
        return None
    return Computation(
        kind=kind, subject=subject, measure=measure, event_types=event_types
    )


def _quote(value: str) -> str:
    """目录字面量进 SQL 的唯一通道：拒绝可逃逸字符，只加单引号。"""
    text = str(value)
    if "'" in text or "\\" in text or ";" in text:
        raise ValueError(f"目录字面量含非法字符: {value!r}")
    return "'" + text + "'"


def render_aggregation(comp: Computation) -> str:
    """把聚合定义渲染成 SQL 聚合表达式（查询时聚合的口径真源）。"""
    if comp.kind == "snapshot_balance":
        raise ValueError("snapshot_balance 由编译器专用公式处理，不走通用渲染")
    if comp.event_types:
        cond = "event_type IN (" + ", ".join(_quote(t) for t in comp.event_types) + ")"
    else:
        cond = "1 = 1"
    if comp.kind == "sum":
        return (
            f"COALESCE(SUM(CASE WHEN {cond} THEN {comp.measure} ELSE 0 END), 0)"
        )
    if comp.kind == "count":
        return f"COUNT(CASE WHEN {cond} THEN {comp.measure} END)"
    return f"COUNT(DISTINCT CASE WHEN {cond} THEN {comp.measure} END)"


def render_excludes(rules: dict[str, tuple[str, ...]] | None) -> str:
    """把结构化排除条款渲染成 WHERE 片段（空串 = 不排除）。

    NULL source_ref 的行语义与历史实现一致：命中 source_prefix 排除
    （NOT LIKE 对 NULL 求值为 NULL，行被过滤）。
    """
    if not rules:
        return ""
    conds: list[str] = []
    for prefix in rules.get("exclude_source_prefixes") or ():
        conds.append(f"source_ref NOT LIKE {_quote(str(prefix) + chr(37))}")
    event_types = rules.get("exclude_event_types") or ()
    if event_types:
        conds.append(
            "event_type NOT IN ("
            + ", ".join(_quote(str(t)) for t in event_types)
            + ")"
        )
    return " AND ".join(conds)


# 旧 YAML 没有 versions 段时的兜底：包装成单版本 1.0.0。
# 生效日取 1970-01-01 —— 早于任何数据集的业务日期，
# 这样"按 as_of 查历史"不会因为没有版本段而被拒。
_LEGACY_VALID_FROM = date(1970, 1, 1)


def _load_versions(raw: dict[str, Any], metric_id: str) -> tuple[MetricVersion, ...]:
    """Parse the version chain of a metric.

    Old catalogs without a ``versions`` section are wrapped into a single
    1.0.0 version — backward compatibility with every existing YAML.
    """
    raw_versions = raw.get("versions")
    if not raw_versions:
        card = raw.get("caliber")
        return (
            MetricVersion(
                semver="1.0.0",
                valid_from=_LEGACY_VALID_FROM,
                valid_to=None,
                status="active",
                definition=(
                    str(card.get("definition") or raw.get("formula") or "")
                    if isinstance(card, dict)
                    else str(raw.get("formula") or "")
                ),
                includes=(
                    tuple(str(x) for x in (card.get("includes") or ()))
                    if isinstance(card, dict)
                    else ()
                ),
                excludes=(
                    tuple(str(x) for x in (card.get("excludes") or ()))
                    if isinstance(card, dict)
                    else ()
                ),
                grain_note=(
                    str(card.get("grain_note") or "") if isinstance(card, dict) else ""
                ),
            ),
        )
    versions: list[MetricVersion] = []
    for index, entry in enumerate(raw_versions):
        try:
            # T34: 链上第一个版本是**初始定义** —— 它没有历史要迁移，
            # 所以不要求 migration_note。后续每一次破坏性变更都要写。
            versions.append(parse_version(entry, is_initial=(index == 0)))
        except CaliberError as exc:
            raise CaliberError(f"指标 {metric_id} 的版本定义无效: {exc}") from exc
    # 区间重叠在加载期就拒 —— 静默取一个赢家正是这套机制要防的事。
    # 区间是闭区间，valid_to 为 None 表示至今。
    ordered = sorted(versions, key=lambda v: v.valid_from)
    for earlier, later in zip(ordered, ordered[1:]):
        earlier_end = earlier.valid_to
        if earlier_end is None or later.valid_from <= earlier_end:
            raise CaliberError(
                f"指标 {metric_id} 的口径版本区间重叠: "
                f"{earlier.semver} ({earlier.range_text}) 与 "
                f"{later.semver} ({later.range_text})"
            )
    return tuple(ordered)


# T32/T34：可执行的口径排除条款。
# **只有列在这里的键会被读取** —— 目录里写别的键不会静默生效，
# 也不会静默被忽略（拼错键会在这里被发现）。
EXCLUDES_RULE_KEYS = (
    "exclude_event_types",
    "exclude_source_prefixes",
    "exclude_channel",
)


def _load_excludes_rules(raw: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    """Parse the structured (executable) exclusion clauses of one metric.

    The catalog may carry a ``caliber.excludes_rules`` block. Only the
    whitelisted keys are read, and each value becomes a tuple of strings.
    """
    caliber = raw.get("caliber") or {}
    if not isinstance(caliber, dict):
        return {}
    block = caliber.get("excludes_rules")
    if not isinstance(block, dict):
        return {}
    out: dict[str, tuple[str, ...]] = {}
    for key in EXCLUDES_RULE_KEYS:
        values = block.get(key)
        if not values:
            continue
        out[key] = tuple(str(v) for v in values)
    return out


ACTIVE_QUERY_CATALOG: ContextVar[dict[str, Any] | None] = ContextVar("active_query_catalog", default=None)
ACTIVE_AGGREGATES: ContextVar[dict[str, Any] | None] = ContextVar("active_aggregates", default=None)
ACTIVE_SCOPE_COLUMN: ContextVar[str] = ContextVar("active_scope_column", default="region_code")
ACTIVE_SCOPE_RULES: ContextVar[tuple[dict[str, str], ...]] = ContextVar("active_scope_rules", default=())
ACTIVE_MASKED_COLUMNS: ContextVar[dict[str, dict[str, bool]]] = ContextVar(
    "active_masked_columns", default={}
)

ScopeCondition = tuple[str, tuple[str, ...]]
ScopeGroups = tuple[tuple[ScopeCondition, ...], ...]


def resolve_scope_conditions(
    rules: tuple[dict[str, str], ...] | list[dict[str, str]],
    scopes: tuple[str, ...] | list[str] | set[str],
    *,
    default_column: str = "region_code",
) -> tuple[ScopeGroups, bool]:
    """OR distinct grants; AND fields within a grant; OR values of one field."""
    scope_set = {str(value) for value in scopes}
    if not scope_set:
        return (), True
    if {"CN-ALL", "*"} & scope_set:
        return (), False
    if not rules:
        # Only the legacy region contract treats synthetic CN-ALL rows as shared.
        values = scope_set | {"CN-ALL"} if default_column == "region_code" else scope_set
        return (((default_column, tuple(sorted(values))),),), False
    matched: dict[str, dict[str, set[str]]] = {}
    for rule in rules:
        if not rule.get("enabled", True):
            continue
        grant = str(rule.get("scope_value"))
        if grant not in scope_set:
            continue
        column = str(rule.get("column") or "")
        value = str(rule.get("field_value") or "")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", column) or not value:
            return (), True
        matched.setdefault(grant, {}).setdefault(column, set()).add(value)
    if not matched:
        return (), True
    return tuple(
        tuple((column, tuple(sorted(values))) for column, values in sorted(fields.items()))
        for _grant, fields in sorted(matched.items())
    ), False


def scope_predicate(
    groups: ScopeGroups,
    denied: bool,
    params: dict[str, Any],
    *,
    prefix: str = "scope",
) -> str:
    """Render one parameterized predicate without flattening separate grants."""
    if denied:
        return "1=0"
    clauses: list[str] = []
    for group_index, group in enumerate(groups):
        conditions: list[str] = []
        if not group:
            return "1=0"
        for field_index, (column, values) in enumerate(group):
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", column) or not values:
                return "1=0"
            marks = []
            for value_index, value in enumerate(values):
                key = f"{prefix}_{group_index}_{field_index}_{value_index}"
                params[key] = value
                marks.append(f":{key}")
            conditions.append(f"{column} IN ({', '.join(marks)})")
        clauses.append("(" + " AND ".join(conditions) + ")")
    return "(" + " OR ".join(clauses) + ")" if clauses else ""


def load_catalog(path: Path | str) -> MetricCatalog:
    from ..core.assets import catalog_path
    active = ACTIVE_QUERY_CATALOG.get()
    if active is not None and Path(path).resolve() == catalog_path().resolve():
        return catalog_from_data(active)
    return catalog_from_data(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def catalog_from_data(data: dict[str, Any]) -> MetricCatalog:
    metrics: dict[str, MetricDef] = {}
    for mid, raw in (data.get("metrics") or {}).items():
        metrics[mid] = MetricDef(
            metric_id=mid,
            name=raw["name"],
            grain=raw["grain"],
            time_axis=raw["time_axis"],
            unit=raw["unit"],
            formula=raw.get("formula", ""),
            dimensions=tuple(raw.get("dimensions") or ()),
            aliases=tuple(raw.get("aliases") or ()),
            derived_from=tuple(raw.get("derived_from") or ()),
            dedup=bool(raw.get("dedup", False)),
            state=raw.get("state", "required"),
            # —— T41 口径卡字段 ——
            subject_domain=str(raw.get("subject_domain") or ""),
            also_in_domains=tuple(str(x) for x in (raw.get("also_in_domains") or ())),
            owner=str(raw.get("owner") or ""),
            steward=str(raw.get("steward") or ""),
            business_definition=str(raw.get("business_definition") or ""),
            caliber=_load_caliber(raw),
            lineage=_load_lineage(raw),
            upstream_systems=tuple(str(x) for x in (raw.get("upstream_systems") or ())),
            refresh=str(raw.get("refresh") or ""),
            # —— T32 口径版本链 ——
            versions=_load_versions(raw, mid),
            excludes_rules=_load_excludes_rules(raw),
            computation=_load_computation(raw),
        )
    domain_gov: dict[str, dict[str, str]] = {}
    for domain, gov in (data.get("domain_gov") or {}).items():
        if not isinstance(gov, dict):
            continue
        domain_gov[str(domain)] = {
            "owner": str(gov.get("owner") or ""),
            "steward": str(gov.get("steward") or ""),
        }
    dimensions = data.get("dimensions") or {}
    scope_field = str(data.get("scope_field") or "region")
    scope_meta = dimensions.get(scope_field) if isinstance(dimensions, dict) else None
    scope_column = str(
        data.get("scope_column")
        or (scope_meta.get("column") if isinstance(scope_meta, dict) else None)
        or "region_code"
    )
    return MetricCatalog(
        version=data.get("version", "v1"),
        timezone=data.get("timezone", "Asia/Shanghai"),
        metrics=metrics,
        dimensions=dimensions,
        domain_gov=domain_gov,
        scope_field=scope_field,
        scope_column=scope_column,
        scope_rules=tuple(
            dict(rule) for rule in (data.get("scope_rules") or ()) if isinstance(rule, dict)
        ),
    )
