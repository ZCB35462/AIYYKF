"""P4-A：统一企业助手编排（固定角色）—— 规则路由 + 数据/知识双块 + 汇总。

职责边界：
- **classify() 规则优先**（关键词与业务词表），模型可选且只在规则无法判定时参考；
  模型/注入文本都不能改路由、不能造意图（intents 只来自规则与显式 data_request）。
- **answer()** 两块分别执行、分别判定权限：
  - data：analysis.enterprise_query.query（6 主题/21 指标，白名单 SQL）；
  - knowledge：knowledge.answer.answer_policy_question（授权语料问答）。
- 汇总统一 answer_run_id，子任务各自保留 run_id；单侧失败 → partial，
  **不补 0、不编造另一侧**；缺失值保持 None/缺行，不做任何数值加工。
- 本模块不产 SQL、不接受表名/字段注入 —— 全部数值来自受控查询原样透传。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from .enterprise_query import SUBJECTS, EnterpriseQueryError, query

__all__ = [
    "TASK_TYPES",
    "Route",
    "AssistantAnswer",
    "classify",
    "answer",
]

TASK_TYPES = ("data", "knowledge", "combined", "clarification", "unsupported")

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


def _derive_tables() -> tuple[dict[str, tuple[str, ...]], tuple[tuple[str, str, str], ...]]:
    """从 SUBJECTS 派生主题/指标词表；主题集合漂移（如 P4-B 扩表）自动跟进。"""
    subject_kw: dict[str, tuple[str, ...]] = {}
    metric_kw: list[tuple[str, str, str]] = []
    for sid, spec in SUBJECTS.items():
        subject_kw[sid] = tuple(
            dict.fromkeys([str(spec.name), *_SUBJECT_SYNONYMS.get(sid, ())])
        )
        for mid, mspec in spec.metrics.items():
            if str(mspec.name):
                metric_kw.append((str(mspec.name), str(sid), str(mid)))
    metric_kw.sort(key=lambda item: len(item[0]), reverse=True)  # 长词优先
    return subject_kw, tuple(metric_kw)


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


def classify(question: str, *, model: Callable[[str], str] | None = None) -> Route:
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

    dates = _DATE_RE.findall(q)
    period = (
        {"start": dates[0], "end": dates[1]}
        if len(dates) >= 2 and dates[0] < dates[1]
        else None
    )
    if period:
        reasons.append(f"期间：{period['start']}~{period['end']}")

    data_intent: dict[str, Any] | None = None
    if hit_metrics:
        subject = hit_metrics[0][0]
        metrics = tuple(dict.fromkeys(m for s, m in hit_metrics if s == subject))
        data_intent = {
            "subject": subject,
            "metrics": list(metrics),
            "period": period,
            "group_by": [],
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
        return Route(
            "clarification",
            None,
            None,
            tuple(reasons + [f"识别到数据主题「{subjects[0]}」但未指明指标，请补充指标"]),
            0.5,
        )
    if weak_hits:
        # 未知主题 + 疑问句式：先澄清，不让“怎么样/如何”劫持成知识
        if any(w in q for w in _INQUIRY_SHAPE):
            return Route(
                "clarification",
                None,
                None,
                tuple(reasons + ["未识别到受支持的主题/指标，请指明业务主题或指标"]),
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
    return Route("unsupported", None, None, tuple(reasons + ["无匹配的受控数据/知识意图"]), 0.9)


def _run_data(
    intent: Mapping[str, Any],
    ctx: Any,
    database_path: Any,
    answer_run_id: str,
) -> dict[str, Any]:
    """数据块：受控查询原样透传（单位/期间/缺失语义不加工）。"""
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
    try:
        result = query(
            str(intent.get("subject") or ""),
            list(intent.get("metrics") or []),
            dict(intent.get("period") or {}),
            group_by=list(intent.get("group_by") or []) or None,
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
    except Exception as exc:  # noqa: BLE001 — 任何执行失败都显式失败，不编数
        return {
            "status": "failed",
            "error_code": "DATA_EXECUTION_ERROR",
            "run_id": _new_run_id("entq"),
            "answer_run_id": answer_run_id,
            "facts": None,
            "limitations": [f"数据侧执行失败：{exc}"],
        }
    return {
        "status": str(result.get("status") or "completed"),
        "run_id": str(result.get("run_id") or _new_run_id("entq")),
        "answer_run_id": answer_run_id,
        "facts": {
            "totals": result.get("totals"),
            "unit": result.get("unit"),
            "period": result.get("period"),
            "rows": result.get("rows"),
            # P5-C：中文展示标签（新增键，不破坏现有字段）
            "labels": result.get("labels"),
            "subject_name": result.get("subject_name"),
            # G1-B：选图元信息（新增键，原样透传；不改既有键）
            "chart_hint": result.get("chart_hint"),
        },
        "limitations": [str(x) for x in (result.get("limitations") or ())],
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
) -> AssistantAnswer:
    """统一应答：data/knowledge 双块独立执行、独立权限、统一 answer_run_id。

    - data_request 是无自然语言映射的显式入口（确定性测试/程序调用）；
    - database_path 是**企业演示库**路径（ent_* 表）；None 走
      enterprise_query 默认解析（assets/enterprise-demo/data）——
      H1-A：零售业务库不是企业库，调用方不得混用；传错库显式失败（SOURCE_MISSING），
      绝不拿错表出数；
    - 单侧失败 → partial，缺失不补 0、不编造另一侧；
    - 汇总文本是确定性拼接（无模型），数值全部原样来自受控结果。
    """
    answer_run_id = _new_run_id("ans")
    route = classify(question)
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
        _run_data(data_intent, ctx, database_path, answer_run_id) if data_intent else None
    )
    knowledge_block = (
        _run_knowledge(str(question or ""), ctx, corpus_dir, answer_run_id)
        if knowledge_intent
        else None
    )

    blocks = [b for b in (data_block, knowledge_block) if b is not None]
    ok = [b for b in blocks if _block_ok(b)]
    status = "completed" if len(ok) == len(blocks) else "partial"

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
