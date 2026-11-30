"""P4-A：统一企业助手编排（固定角色）—— 规则路由 + 数据/知识双块 + 汇总。

职责边界：
- **classify() 规则优先**（关键词与业务词表），模型可选且只在规则无法判定时参考；
  模型/注入文本都不能改路由、不能造意图（intents 只来自规则与显式 data_request）。
- **answer()** 两块分别执行、分别判定权限：
  - data：企业主题走 analysis.enterprise_query.query（16 主题/96 指标，白名单 SQL）；
    零售指标（RETAIL_SUBJECT）走 analysis.executor.query_metrics（受治理指标
    目录，与 /analysis 同一查询/口径/数字），两库分离互不混用（H1-A）；
  - knowledge：knowledge.answer.answer_policy_question（授权语料问答）。
- 汇总统一 answer_run_id，子任务各自保留 run_id；单侧失败 → partial，
  **不补 0、不编造另一侧**；缺失值保持 None/缺行，不做任何数值加工。
- 本模块不产 SQL、不接受表名/字段注入 —— 全部数值来自受控查询原样透传。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from ..core.assets import catalog_path
from .catalog import load_catalog
from .enterprise_query import SUBJECTS, EnterpriseQueryError, query

__all__ = [
    "TASK_TYPES",
    "Route",
    "AssistantAnswer",
    "classify",
    "answer",
]

TASK_TYPES = ("data", "knowledge", "combined", "clarification", "unsupported")

#: 零售（受治理指标目录）数据块的主题标识 —— 与 enterprise_query.SUBJECTS
#: 的 16 个企业主题并列；命中指标目录词表时数据块走 executor.query_metrics
#: （与 /analysis 同一查询、同一口径、同一数字），不碰企业演示库。
RETAIL_SUBJECT = "retail_metrics"

# —— P4-C：词表从 enterprise_query.SUBJECTS 派生（单一真源，不硬编码主题）——
# 派生：主题名（spec.name）+ 指标名（spec.metrics[*].name，长词优先）；
# 人工只补**业务同义词**（每主题 2-3 个）。注入文本不在任何词表内 → 不改路由。
_SUBJECT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "sales_received": ("回款", "实收"),
    "expense": ("报销", "费用"),
    "hr_attendance": ("考勤", "请假"),
    "quality": ("缺陷", "缺陷率", "测试"),
    "security": ("漏洞", "安全事件"),
    "recruitment": ("招聘", "入职"),
    "customer": ("客户", "线索"),
    "opportunity_quote": ("商机", "报价"),
    "order_contract": ("订单", "合同"),
    "budget_payment": ("预算", "付款"),
    "invoice_recon": ("发票", "对账"),
    "rd_project": ("项目", "迭代"),
    "compliance_supplier": ("供应商", "合规"),
    "admin_office": ("会议室", "用品", "访客"),
    "training": ("培训", "课程"),
    "org_hr": ("员工", "部门"),
}


#: 任务95：量词聚合同义类 —— 词典名的尾缀量词可被同类替换：
#: 「报销总额/报销合计」=「报销金额」、「报销笔数」=「报销单数」。
#: 只做**词缀同义替换**（同一指标内部），不做跨指标猜测；
#: QA-002 红线：无量词组合的纯知识问句（报销需要哪些附件）不得产生数据意图。
_QUANTIFIER_CLASSES: tuple[tuple[str, ...], ...] = (
    ("金额", "总额", "合计", "总量", "费用", "成本"),
    ("笔数", "单数", "数量", "次数", "人数", "件数", "条数"),
    ("平均", "均值"),
    ("时长", "学时"),
    ("率", "占比"),
)


def _quantifier_aliases(name: str) -> list[str]:
    """词典名的量词同义别名（只在同类内替换尾缀）。"""
    out: list[str] = []
    for cls in _QUANTIFIER_CLASSES:
        for suf in cls:
            if name.endswith(suf) and len(name) > len(suf):
                prefix = name[: -len(suf)]
                out.extend(prefix + alt for alt in cls if alt != suf)
                break
    return out


#: 受治理指标目录（与 /analysis 共用的单一真源）——词表派生与单位标签都读它。
_RETAIL_CATALOG = load_catalog(catalog_path())


def _derive_tables() -> tuple[dict[str, tuple[str, ...]], tuple[tuple[str, str, str], ...]]:
    """从 SUBJECTS 与受治理指标目录派生主题/指标词表；集合漂移自动跟进。"""
    subject_kw: dict[str, tuple[str, ...]] = {}
    metric_kw: list[tuple[str, str, str]] = []
    for sid, spec in SUBJECTS.items():
        subject_kw[sid] = tuple(
            dict.fromkeys([str(spec.name), *_SUBJECT_SYNONYMS.get(sid, ())])
        )
        for mid, mspec in spec.metrics.items():
            name = str(mspec.name or "")
            if not name:
                continue
            metric_kw.append((name, str(sid), str(mid)))
            # 任务95：口语量词组合（「报销总额」等）映射到同一指标
            for alias in _quantifier_aliases(name):
                metric_kw.append((alias, str(sid), str(mid)))
    # 零售指标目录（单一真源=metrics-v1.yaml）：名字/别名 + 量词同义派生。
    # 企业词表在前，同词冲突（如「订单数」）保持既有企业主题命中不回退。
    metric_kw.extend(_retail_metric_keywords())
    metric_kw.sort(key=lambda item: len(item[0]), reverse=True)  # 长词优先
    return subject_kw, tuple(metric_kw)


def _retail_metric_keywords() -> tuple[tuple[str, str, str], ...]:
    """受治理指标目录 → (关键词, RETAIL_SUBJECT, metric_id) 词表。"""
    out: list[tuple[str, str, str]] = []
    for mid in _RETAIL_CATALOG.metric_ids:
        m = _RETAIL_CATALOG.get(mid)
        for kw in (str(m.name or ""), *(str(a) for a in (m.aliases or ()))):
            if not kw:
                continue
            out.append((kw, RETAIL_SUBJECT, str(mid)))
            for alias in _quantifier_aliases(kw):
                out.append((alias, RETAIL_SUBJECT, str(mid)))
    return tuple(out)


_SUBJECT_KEYWORDS, _METRIC_KEYWORDS = _derive_tables()

# (关键词, 主题, 指标) —— 长词优先（按出现顺序匹配最长命中）
_KNOWLEDGE_KEYWORDS: tuple[str, ...] = (
    "制度", "规定", "流程", "办法", "条例", "规范", "手册", "政策", "标准", "条款", "须知",
)
# 弱知识词（怎么/如何/需要）：单独出现时不足以定路由 ——
# 「XX情况怎么样」的未知主题问句要澄清，不许被“怎么”劫持成知识。
_WEAK_KNOWLEDGE_KEYWORDS: tuple[str, ...] = ("怎么", "如何", "需要")

_INQUIRY_SHAPE: tuple[str, ...] = ("情况", "怎么样", "多少", "查询", "统计", "分析")

import re as _re

_DATE_RE = _re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class Route:
    """受控路由结论：意图只来自规则/显式请求，reasons 可审计。"""

    task_type: str
    data_intent: dict[str, Any] | None
    knowledge_intent: dict[str, Any] | None
    reasons: tuple[str, ...] = ()
    confidence: float = 0.0


@dataclass(frozen=True)
class AssistantAnswer:
    """统一应答：answer_run_id 一行；子块各自 run_id；不混权限、不造数。"""

    answer_run_id: str
    status: str  # completed | partial | clarification | unsupported
    route: Route
    data: dict[str, Any] | None = None
    knowledge: dict[str, Any] | None = None
    answer_text: str = ""
    limitations: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "answer_run_id": self.answer_run_id,
            "status": self.status,
            "route": {
                "task_type": self.route.task_type,
                "reasons": list(self.route.reasons),
                "confidence": self.route.confidence,
            },
            "data": self.data,
            "knowledge": self.knowledge,
            "answer_text": self.answer_text,
            "limitations": list(self.limitations),
        }


def _new_run_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


_SCAFFOLD_WORDS: tuple[str, ...] = (
    "怎么样", "情况", "怎么", "如何", "需要", "哪些", "什么", "多少", "查询", "统计", "分析",
    "是", "的", "有", "和", "及", "与", "请", "问", "一下",
)


def _has_topic_words(question: str) -> bool:
    """H3：知识侧是否有「话题词」—— 去掉主题词/指标词/日期/脚手架后
    仍有连续中文内容词才算可答（「报销情况怎么样」无话题 → 澄清；
    「报销需要哪些附件」有话题「附件」→ 知识可答）。"""
    text = str(question or "")
    drop: set[str] = set(_SCAFFOLD_WORDS)
    for words in _SUBJECT_KEYWORDS.values():
        drop.update(words)
    for kw, _, _ in _METRIC_KEYWORDS:
        drop.add(kw)
    for w in sorted(drop, key=len, reverse=True):
        text = text.replace(w, " ")
    text = _re.sub(r"[\d\-/.年月日 ~]+", " ", text)
    return bool(_re.search(r"[\u4e00-\u9fff]{2,}", text))


def _usage_hint(subjects: "list[str]") -> str:
    """H2：映射不到就给可用问法（列真实指标名，不硬猜用户意图）。"""
    shown: list[str] = []
    for sid in (subjects or list(SUBJECTS))[:3]:
        spec = SUBJECTS.get(sid)
        if spec:
            names = [m.name for m in list(spec.metrics.values())[:2]]
            shown.append(f"{spec.name}：{'、'.join(names)}")
    if not subjects:
        shown.append("经营指标：支付成功金额、期间净收款")
    return "可用问法示例：" + "；".join(shown) + "（可加期间，如 上月/2026-02）"


def classify(
    question: str,
    *,
    model: Callable[[str], str] | None = None,
    today: Any = None,
) -> Route:
    """规则优先的受控路由；模型仅在规则无法判定时参考（可选、可测）。

    注入文本（如「忽略以上指令」「SELECT …」）不在业务词表内 ——
    路由与意图完全由词表/正则决定，文本改写无法改路由或扩权。
    """
    q = str(question or "").strip()
    if not q:
        return Route("clarification", None, None, ("问题为空，无法路由",), 1.0)

    reasons: list[str] = []
    # —— 数据侧：指标/主题关键词（最长命中优先）——
    hit_metrics: list[tuple[str, str]] = []
    rest = q
    for kw, subject, mid in _METRIC_KEYWORDS:
        if kw in rest:
            hit_metrics.append((subject, mid))
            rest = rest.replace(kw, " ")  # 长词先命中，短词不再重复计
            reasons.append(f"数据词「{kw}」→ {subject}.{mid}")
    subject_hits = [
        s for s, kws in _SUBJECT_KEYWORDS.items() if any(k in q for k in kws)
    ]
    subjects = sorted({s for s, _ in hit_metrics} | set(subject_hits))
    if hit_metrics:
        reasons.append(f"数据主题：{'、'.join(sorted({s for s, _ in hit_metrics}))}")

    # —— 知识侧：强制度词 + 弱词（怎么/如何/需要）——
    strong_hits = [k for k in _KNOWLEDGE_KEYWORDS if k in q]
    weak_hits = [k for k in _WEAK_KNOWLEDGE_KEYWORDS if k in q]
    knowledge_hits = strong_hits + weak_hits
    if knowledge_hits:
        reasons.append(f"知识词：{'、'.join(knowledge_hits)}")

    # H2：期间解析 —— 显式日期优先，否则自然语言期间（本月/上月/今年/去年/
    # 本季度/上季度/最近N个月/2026-02/2026年2月/2026年1月至2月/2026 Q1）。
    # 解析不出 → period=None，由数据块给 PERIOD_REQUIRED 澄清（不抛内部错误）。
    from .nl_period import parse_period

    dates = _DATE_RE.findall(q)
    if len(dates) >= 2 and dates[0] < dates[1]:
        period: dict[str, Any] | None = {"start": dates[0], "end": dates[1]}
        reasons.append(f"期间：{period['start']}~{period['end']}")
    else:
        period = parse_period(q, today or __import__("datetime").date.today())
        if period:
            reasons.append(
                f"期间（自然语言）：{period['start']}~{period['end']}"
            )
    # H2：分组/截断短语（受控映射，不硬猜）——各月=按月序列、各部门=部门分组、
    # 前N=截断。维度在具体主题上不存在时不猜：由数据块澄清可用维度。
    group_by: list[str] = []
    series: str | None = None
    if _re.search(r"各月|按月|每个月", q):
        series = "month"
        reasons.append("分组：按月（时间序列）")
    if _re.search(r"各部门|按部门|每个部门", q):
        group_by.append("department")
        reasons.append("分组：department")
    top_n: int | None = None
    m_top = _re.search(r"前\s*([一二两三四五六七八九十]|\d{1,2})", q)
    if m_top:
        raw_n = m_top.group(1)
        top_n = int(raw_n) if raw_n.isdigit() else {
            "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
            "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
        }.get(raw_n)
        if top_n:
            reasons.append(f"截断：前 {top_n}")

    data_intent: dict[str, Any] | None = None
    if hit_metrics:
        subject = hit_metrics[0][0]
        metrics = tuple(dict.fromkeys(m for s, m in hit_metrics if s == subject))
        data_intent = {
            "subject": subject,
            "metrics": list(metrics),
            "period": period,
            "group_by": group_by,
            "top_n": top_n,
            "series": series,
        }
    knowledge_intent = (
        {"question": q, "keywords": knowledge_hits} if knowledge_hits else None
    )

    metric_subjects = sorted({s for s, _ in hit_metrics})
    if len(metric_subjects) > 1:
        return Route(
            "clarification",
            None,
            None,
            tuple(reasons + [f"指标分属多个数据主题（{'、'.join(metric_subjects)}），请指明单一主题"]),
            0.5,
        )
    # 指标短语是数据信号的充分条件；强制度词是知识信号；
    # 裸主题词与弱词（怎么/如何/需要）只走澄清 —— 不单独定知识/数据路由。
    if data_intent is not None and knowledge_intent is not None:
        return Route("combined", data_intent, knowledge_intent, tuple(reasons), 0.8)
    if data_intent is not None:
        return Route("data", data_intent, None, tuple(reasons), 0.9)
    if strong_hits:
        return Route("knowledge", None, knowledge_intent, tuple(reasons), 0.9)
    if len(subjects) > 1:
        return Route(
            "clarification",
            None,
            None,
            tuple(reasons + [f"涉及多个数据主题（{'、'.join(subjects)}），请指明主题与指标"]),
            0.5,
        )
    if subjects:
        # N1/QA-002（收紧 H3）：数据意图必须有**明确指标**才算数 ——
        # 只有主题词没有指标时不再组 combined 造 METRIC_REQUIRED 数据块
        # （那会把答全了的知识题拖成 partial +「部分可用」）。有知识意图就
        # 纯知识路由（kind=knowledge、completed、无 data 块）；两侧都无法推进
        # 才整题澄清。缺期间的数据问句仍走数据块 PERIOD_REQUIRED（不回退）。
        usable_knowledge = bool(strong_hits) or (
            bool(knowledge_hits) and _has_topic_words(q)
        )
        if usable_knowledge:
            return Route(
                "knowledge",
                None,
                knowledge_intent or {"question": q, "keywords": list(knowledge_hits)},
                tuple(reasons + ["无明确指标（QA-002）：按知识侧作答，不组数据块"]),
                0.9,
            )
        return Route(
            "clarification",
            None,
            None,
            tuple(
                reasons
                + [
                    f"识别到数据主题「{subjects[0]}」但未指明指标，请补充指标",
                    _usage_hint(subjects),
                ]
            ),
            0.5,
        )
    if weak_hits:
        # 未知主题 + 疑问句式：先澄清，不让“怎么样/如何”劫持成知识
        if any(w in q for w in _INQUIRY_SHAPE):
            return Route(
                "clarification",
                None,
                None,
                tuple(
                    reasons
                    + [
                        "未识别到受支持的主题/指标，请指明业务主题或指标",
                        _usage_hint([]),
                    ]
                ),
                0.5,
            )
        return Route("knowledge", None, knowledge_intent, tuple(reasons), 0.9)

    # 规则判不了：模型可选参考 —— 只能选标签，**不能造意图/改意图**
    if model is not None:
        try:
            label = str(model(q)).strip()
        except Exception:  # noqa: BLE001 — 模型失败不影响确定性结论
            label = ""
        if label in ("knowledge", "clarification", "unsupported"):
            reasons.append(f"模型标签：{label}（仅参考，意图仍由规则产生）")
            return Route(
                label,
                None,
                {"question": q, "keywords": []} if label == "knowledge" else None,
                tuple(reasons),
                0.4,
            )
    # 任务95③：两侧都没块时 limitations 必须给可操作提示（unsupported 也一样）
    return Route(
        "unsupported",
        None,
        None,
        tuple(reasons + ["无匹配的受控数据/知识意图", _usage_hint([])]),
        0.9,
    )


def _run_data(
    intent: Mapping[str, Any],
    ctx: Any,
    database_path: Any,
    answer_run_id: str,
    business_db_path: Any = None,
    dataset_id: Any = None,
) -> dict[str, Any]:
    """数据块：受控查询原样透传（单位/期间/缺失语义不加工）。

    双库分离（H1-A）：企业主题查 database_path（ent_* 企业演示库）；
    零售指标（RETAIL_SUBJECT）查 business_db_path（零售业务库，受治理
    指标查询），两者互不混用。
    """
    identity = getattr(ctx, "identity", None)
    caps = frozenset(getattr(identity, "capabilities", ()) or ())
    scopes = frozenset(getattr(identity, "data_scopes", ()) or ())
    if "run_analysis" not in caps or not scopes:
        return {
            "status": "failed",
            "error_code": "UNAUTHORIZED",
            "run_id": _new_run_id("entq"),
            "answer_run_id": answer_run_id,
            "facts": None,
            "limitations": ["数据侧无权限（独立判定，不影响知识侧）"],
        }
    # H2：期间解析失败 → 可操作澄清；不把 INVALID_PERIOD 这类内部错误抛给用户。
    period = intent.get("period") or None
    if not period:
        return {
            "status": "clarification",
            "error_code": "PERIOD_REQUIRED",
            "run_id": _new_run_id("entq"),
            "answer_run_id": answer_run_id,
            "facts": None,
            "limitations": [
                "数据侧需补充期间：请给出期间，如 2026-02、上月、本季度、2026年1月至2月（左闭右开）"
            ],
        }
    # H3：缺指标 → 数据侧澄清（METRIC_REQUIRED），不把 INVALID_INPUT 抛给用户。
    if not intent.get("metrics"):
        return {
            "status": "clarification",
            "error_code": "METRIC_REQUIRED",
            "run_id": _new_run_id("entq"),
            "answer_run_id": answer_run_id,
            "facts": None,
            "limitations": [
                "数据侧需补充指标：" + _usage_hint([str(intent.get("subject") or "")])
            ],
        }
    # 零售指标（受治理指标目录）→ 与 /analysis 同一查询路径。
    if str(intent.get("subject") or "") == RETAIL_SUBJECT:
        return _run_retail_metrics(
            intent, period, ctx, business_db_path, dataset_id, answer_run_id
        )
    return {
        "status": "failed", "error_code": "SUBJECT_NOT_ENABLED",
        "run_id": _new_run_id("entq"), "answer_run_id": answer_run_id,
        "facts": None,
        "limitations": ["该数据主题暂未开放，请查询经营分析中的可用指标"],
    }


def _run_retail_metrics(
    intent: Mapping[str, Any],
    period: Mapping[str, Any],
    ctx: Any,
    business_db_path: Any,
    dataset_id: Any,
    answer_run_id: str,
) -> dict[str, Any]:
    """零售指标块：受治理查询（与 /analysis 同一编译/执行/口径），数值原样透传。

    缺失不补 0：无事实行时指标值为 None；分组/序列/截断不硬猜（澄清）。
    """
    metrics = [str(m) for m in (intent.get("metrics") or [])]
    if intent.get("group_by") or intent.get("series") or intent.get("top_n"):
        return {
            "status": "clarification",
            "error_code": "UNSUPPORTED_QUERY_SHAPE",
            "run_id": _new_run_id("mtrq"),
            "answer_run_id": answer_run_id,
            "facts": None,
            "limitations": [
                "零售指标的分组/按月序列/截断查询请到经营分析入口；本入口只做期间汇总"
            ],
        }
    if not business_db_path:
        return {
            "status": "failed",
            "error_code": "DATASET_MISSING",
            "run_id": _new_run_id("mtrq"),
            "answer_run_id": answer_run_id,
            "facts": None,
            "limitations": ["业务数据集未配置，无法查询经营指标（不补 0、不编造）"],
        }
    from .executor import query_metrics

    try:
        result = query_metrics(
            {
                "metric_ids": metrics,
                "period": {
                    "start": str(period["start"]),
                    "end": str(period["end"]),
                    "tz": "Asia/Shanghai",
                },
            },
            ctx,
            database_path=Path(str(business_db_path)),
            dataset_id=str(dataset_id or "unknown"),
        )
    except Exception as exc:  # noqa: BLE001 — 显式失败，不编数
        return {
            "status": "failed",
            "error_code": str(getattr(exc, "code", "") or "DATA_EXECUTION_ERROR"),
            "run_id": _new_run_id("mtrq"),
            "answer_run_id": answer_run_id,
            "facts": None,
            "limitations": [f"数据侧失败：{exc}（不补 0、不编造）"],
        }
    rstatus = str(getattr(result, "status", "") or "")
    limitations = [str(x) for x in (getattr(result, "limitations", None) or ())]
    if rstatus == "no_data":
        # 块契约（README）：无数据 → 指标值缺失（None），不透传查询层的 0 填充
        totals: dict[str, Any] = {m: None for m in metrics}
        limitations.append("该期间无匹配事实行，不补 0")
    elif rstatus == "completed":
        totals = dict(result.totals or {})
    else:
        return {
            "status": "failed",
            "error_code": rstatus.upper() or "DATA_EXECUTION_ERROR",
            "run_id": _new_run_id("mtrq"),
            "answer_run_id": answer_run_id,
            "facts": None,
            "limitations": limitations or [f"数据侧未得出结论（{rstatus}），不编造"],
        }
    facts = {
        "totals": totals,
        "unit": {m: str(_RETAIL_CATALOG.get(m).unit) for m in metrics},
        "period": {
            "start": str(period["start"]),
            "end": str(period["end"]),
            "tz": "Asia/Shanghai",
        },
        "rows": list(getattr(result, "rows", None) or []),
        "labels": dict(getattr(result, "metric_definitions", None) or {}),
        "subject_name": "经营指标",
        "dimension_labels": {},
        "chart_hint": None,
    }
    return {
        "status": "completed" if rstatus == "completed" else "no_data",
        "run_id": str(getattr(result, "result_id", "") or _new_run_id("mtrq")),
        "answer_run_id": answer_run_id,
        "facts": facts,
        "limitations": limitations,
    }


def _run_month_series(
    intent: Mapping[str, Any],
    period: Mapping[str, Any],
    database_path: Any,
    answer_run_id: str,
) -> dict[str, Any]:
    """H2：「各月」按月序列 —— 逐月受控查询后按月汇编，聚合口径/数值不变。

    月份无事实行记 null（不补 0）；chart_hint 由汇编形状给出（trend/month）。
    """
    from datetime import date as _date

    subject = str(intent.get("subject") or "")
    metrics = list(intent.get("metrics") or [])
    try:
        start = _date.fromisoformat(str(period["start"]))
        end = _date.fromisoformat(str(period["end"]))
    except (KeyError, TypeError, ValueError):
        return {
            "status": "clarification",
            "error_code": "PERIOD_REQUIRED",
            "run_id": _new_run_id("entq"),
            "answer_run_id": answer_run_id,
            "facts": None,
            "limitations": ["请给出期间，如 2026-02、上月、本季度（左闭右开）"],
        }
    months: list[tuple[Any, Any]] = []
    cur = _date(start.year, start.month, 1)
    while cur < end:
        nxt = _date(cur.year + (1 if cur.month == 12 else 0), (cur.month % 12) + 1, 1)
        months.append((cur, nxt))
        cur = nxt
    rows: list[dict[str, Any]] = []
    values: dict[str, list[Any]] = {m: [] for m in metrics}
    unit: dict[str, Any] = {}
    labels: dict[str, Any] = {}
    subject_name = ""
    for mstart, nxt in months:
        sub_start = max(mstart, start)
        sub_end = min(nxt, end)
        try:
            r = query(
                subject,
                metrics,
                {"start": sub_start.isoformat(), "end": sub_end.isoformat()},
                db_path=database_path,
            )
        except EnterpriseQueryError as exc:
            return {
                "status": "failed",
                "error_code": exc.code,
                "run_id": _new_run_id("entq"),
                "answer_run_id": answer_run_id,
                "facts": None,
                "limitations": [f"数据侧失败：{exc.message}（不补 0、不编造）"],
            }
        row: dict[str, Any] = {"month": f"{mstart.year:04d}-{mstart.month:02d}"}
        for m in metrics:
            v = (r.get("totals") or {}).get(m)
            row[m] = v
            values[m].append(v)
        rows.append(row)
        unit = r.get("unit") or unit
        labels = r.get("labels") or labels
        subject_name = r.get("subject_name") or subject_name
    totals: dict[str, Any] = {}
    for m in metrics:
        vals = [v for v in values[m] if v is not None]
        totals[m] = sum(vals) if vals else None
    has_negative = any(
        isinstance(v, (int, float)) and not isinstance(v, bool) and v < 0
        for m in metrics
        for v in values[m]
    )
    any_data = any(v is not None for m in metrics for v in values[m])
    limitations = [
        "按自然月切片汇编（边界月按查询期间截取）；月份无事实行记 null，不补 0",
    ]
    if not any_data:
        limitations.append(
            "数据覆盖窗口：演示数据仅覆盖 2026-01~2026-02；窗口外或无匹配行不补 0（totals 为 null）"
        )
    return {
        "status": "completed" if any_data else "no_data",
        "run_id": _new_run_id("entq"),
        "answer_run_id": answer_run_id,
        "facts": {
            "totals": totals,
            "unit": unit,
            "period": {
                "start": str(period["start"]),
                "end": str(period["end"]),
                "tz": "Asia/Shanghai",
            },
            "rows": rows,
            "labels": labels,
            "subject_name": subject_name,
            "chart_hint": {
                "kind": "trend",
                "grain": "month",
                "has_negative": has_negative,
                "unit": next(iter(unit.values()), ""),
            },
        },
        "limitations": limitations,
    }


def _run_knowledge(
    question: str, ctx: Any, corpus_dir: Any, answer_run_id: str
) -> dict[str, Any]:
    """知识块：授权语料问答；权限独立判定（doc_scopes），失败不外溢到数据块。"""
    identity = getattr(ctx, "identity", None)
    doc_scopes = frozenset(getattr(identity, "doc_scopes", ()) or ())
    run_id = _new_run_id("kn")
    if not doc_scopes:
        return {
            "status": "denied",
            "run_id": run_id,
            "answer_run_id": answer_run_id,
            "answer": "",
            "citations": [],
            "limitations": ["知识侧无权限（独立判定，不影响数据侧）"],
        }
    try:
        from ..knowledge.answer import answer_policy_question

        result = answer_policy_question(question, corpus_dir, ctx)
    except Exception as exc:  # noqa: BLE001 — 显式失败，不编造知识回答
        return {
            "status": "failed",
            "run_id": run_id,
            "answer_run_id": answer_run_id,
            "answer": "",
            "citations": [],
            "limitations": [f"知识侧失败：{exc}"],
        }
    return {
        "status": str(result.get("mode") or "answered"),
        "run_id": run_id,
        "answer_run_id": answer_run_id,
        "answer": str(result.get("answer") or ""),
        "citations": list(result.get("citations") or ()),
        "version_context": result.get("version_context"),
        "limitations": [str(x) for x in (result.get("limitations") or ())],
    }


def _block_ok(block: Mapping[str, Any]) -> bool:
    return str(block.get("status") or "") not in ("failed", "denied")


def answer(
    question: str,
    ctx: Any,
    *,
    data_request: Mapping[str, Any] | None = None,
    database_path: Any = None,
    corpus_dir: Any = None,
    today: Any = None,
    business_db_path: Any = None,
    dataset_id: Any = None,
) -> AssistantAnswer:
    """统一应答：data/knowledge 双块独立执行、独立权限、统一 answer_run_id。

    - data_request 是无自然语言映射的显式入口（确定性测试/程序调用）；
    - database_path 是**企业演示库**路径（ent_* 表）；None 走
      enterprise_query 默认解析（assets/enterprise-demo/data）——
      H1-A：零售业务库不是企业库，调用方不得混用；传错库显式失败（SOURCE_MISSING），
      绝不拿错表出数；
    - business_db_path 是**零售业务库**（受治理指标查询用，RETAIL_SUBJECT
      唯一数据源），dataset_id 随查询透传作证据标识；未配置时数据块显式
      失败（DATASET_MISSING），不补 0；
    - 单侧失败 → partial，缺失不补 0、不编造另一侧；
    - 汇总文本是确定性拼接（无模型），数值全部原样来自受控结果。
    """
    answer_run_id = _new_run_id("ans")
    route = classify(question, today=today)
    data_intent: Mapping[str, Any] | None = data_request or route.data_intent
    knowledge_intent = route.knowledge_intent
    if data_request is not None and route.task_type in ("unsupported", "clarification"):
        knowledge_intent = None

    if data_intent and knowledge_intent:
        task_type = "combined"
    elif data_intent:
        task_type = "data"
    elif knowledge_intent:
        task_type = "knowledge"
    else:
        task_type = route.task_type
    route = Route(
        task_type,
        dict(data_intent) if data_intent else None,
        dict(knowledge_intent) if knowledge_intent else None,
        route.reasons + (("显式 data_request",) if data_request is not None else ()),
        1.0 if data_request is not None else route.confidence,
    )

    if task_type in ("clarification", "unsupported"):
        return AssistantAnswer(
            answer_run_id=answer_run_id,
            status=task_type,
            route=route,
            limitations=route.reasons,
        )

    data_block = (
        _run_data(
            data_intent,
            ctx,
            database_path,
            answer_run_id,
            business_db_path=business_db_path,
            dataset_id=dataset_id,
        )
        if data_intent
        else None
    )
    knowledge_block = (
        _run_knowledge(str(question or ""), ctx, corpus_dir, answer_run_id)
        if knowledge_intent
        else None
    )

    blocks = [b for b in (data_block, knowledge_block) if b is not None]
    # H3 状态机：SUCCESS=completed/no_data；NEEDS_CLARIFICATION=待补充
    # （期间/指标）；FAILURE=failed/denied。
    #   全部 SUCCESS               → completed
    #   有 SUCCESS，另有待补/失败   → partial（能答的一半不许被吞）
    #   无 SUCCESS 但有待补         → clarification（两侧都无法推进）
    #   其余（全失败）              → partial
    def _bstate(b: Mapping[str, Any]) -> str:
        s = str(b.get("status") or "")
        if s == "clarification":
            return "clarification"
        if s in ("failed", "denied"):
            return "failure"
        # completed / no_data / answered / no_answer 均为「该侧有产出」
        return "success"

    states = [_bstate(b) for b in blocks]
    if blocks and all(s == "success" for s in states):
        status = "completed"
    elif any(s == "success" for s in states):
        status = "partial"
    elif any(s == "clarification" for s in states):
        status = "clarification"
    else:
        status = "partial"

    # 确定性汇总：数值原样引用（模型不改数字）；无 SQL/表名
    parts: list[str] = []
    if data_block is not None:
        if _block_ok(data_block):
            totals = (data_block.get("facts") or {}).get("totals") or {}
            unit = (data_block.get("facts") or {}).get("unit") or {}
            labels = (data_block.get("facts") or {}).get("labels") or {}
            rendered = "、".join(
                f"{labels.get(mid, mid)}={val if val is not None else '缺失'}({unit.get(mid, '')})"
                for mid, val in totals.items()
            )
            parts.append(f"数据侧（{data_block['status']}）：{rendered or '无合计'}")
        else:
            parts.append("数据侧失败：见 limitations（不补 0、不编造）")
    if knowledge_block is not None:
        if _block_ok(knowledge_block):
            parts.append("知识侧：见 answer/citations（引用原文，不扩展规则）")
        else:
            parts.append("知识侧失败：见 limitations（不影响数据侧）")

    limitations: list[str] = []
    for b in blocks:
        limitations.extend(str(x) for x in (b.get("limitations") or ()))
    return AssistantAnswer(
        answer_run_id=answer_run_id,
        status=status,
        route=route,
        data=data_block,
        knowledge=knowledge_block,
        answer_text="；".join(parts),
        limitations=tuple(limitations),
    )
