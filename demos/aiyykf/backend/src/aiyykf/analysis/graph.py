"""Result-feedback analysis graph (T07): 真问真查.

User question -> model picks a tool -> controlled execution -> observation ->
model decides to continue / clarify / finish. A conclusion that contradicts the
observed evidence is never published: the graph feeds the mismatch back and, if
the model still refuses to revise, falls back to an evidence-based statement.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from ..agents.model_gateway import ModelGateway, classify_transient_error
from ..agents.registry import ToolObservation, ToolRegistry
from ..core.contracts import RequestContext
from ..core.prompt_assets import render_template
from .catalog import MetricCatalog
from .state import AnalysisState

# 免责句为固定文案（交付包 V1.1 §一.4），前端业务推演区块按首行匹配渲染
DEDUCTION_DISCLAIMER = (
    "以下为基于现有数据的业务推演预判，属于可能性分析，非确定发生结果，请结合业务实际确认"
)

# 期间窗口是左闭右开 [start, end)。模型不知道这个约定就会把 end 写成
# 当月最后一天（如 2026-02-28），导致漏掉 2/28 当天全部数据。
# 必须在 prompt 里显式说明，否则取数静默少一天——这是口径错误，不是显示问题。
PERIOD_RULE = (
    "【期间口径】period 是左闭右开区间 [start, end)：包含 start 当天，"
    "不包含 end 当天。查询某个月（如 2 月）必须写 end 为下个月 1 号，"
    "例如 2 月 = {'start':'2026-02-01','end':'2026-03-01'}，"
    "绝不能写成 '2026-02-28'（那样会漏掉 2 月 28 日全天）。"
    "回答里的时间范围写闭区间（如 2026-02-01 至 2026-02-28），不要把 end 的原始值抄给用户。"
)


def build_system_prompt(deduction_enabled: bool = True) -> str:
    """Business answer instructions; facts and visual controls are rendered by the UI."""
    prompt = (
        "你是经营分析助手。先用一至三句直接回答用户本次问题，给出指标中文名、期间、范围、数值和单位。"
        "必要时再用少量短句补充已查证的对比或限制；不要强制分节，不输出固定段数、重复明细表或固定数量的追问。\n"
        "【数据源绑定原则】数字只能来自本轮已授权受控工具的实际结果。"
        "用 list_metrics 发现可用指标，用 query_metrics 查询；工具金额单位为整数分，"
        "面向用户换算为元（÷100），不得从历史答案或模型记忆直接给金额。"
        "指标编号只用于工具参数，正文使用中文业务名称，不输出SQL、物理表名、hash等技术信息。\n"
        "只为当前问题查询必要数据，不为凑段落追加对比、归因或替代指标查询。"
        "无权或缺少事实时简短说明限制，询问用户是否查询其他已授权指标，不擅自选替代范围、指标或期间。"
        "续问需保持用户明确的指标和范围，只修改本次指定条件；条件不明先澄清。\n"
        f"{PERIOD_RULE}\n"
        "口径版本和限制只能引用工具 caliber / metric_versions / limitations；"
        "caliber.calculation_basis=current_uniform 表示本次所有查询期间均按当前统一口径计算，历史期间也不切换旧公式。"
        "当 effective_dates_role=governance_record 时，valid_from/valid_to 仅是口径变更的治理记录，"
        "不是本次结果的公式适用区间；不能仅凭治理生效日推断使用了旧公式或跨期不可比。"
        "字段未声明时不要自行认定统一口径；比较时仍需核对实际版本、范围、单位和limitations，"
        "不要把同一口径当作所有比较都无条件成立。"
        "没有水位则说明更新时间未知，不能用当前时刻代替。零值、无数据、失败、无权必须区分，"
        "无匹配记录不得称为业务金额为零。比率、去重数和均值不能直接加总。\n"
        "不要声称已显示或生成图表，也不要描述界面上存在某种图。"
        "图表、KPI和明细由系统根据真实结构化结果决定；你只解释已核验的数字。\n"
        "【归因红线】相关性不等于根因，禁止凭收支变化编造质量、投放或客户行为原因。"
        "【决策边界红线】不得代办、审批、退款或执行业务动作。"
        "不使用一定、肯定、必将、百分百、必然等绝对化措辞；缺条件不作确定判断。\n"
    )
    if deduction_enabled:
        prompt += (
            "仅当用户明确要求业务推演时，可在事实之后另起一小段，并先写："
            f"{DEDUCTION_DISCLAIMER}。"
            "事实与预判强制隔离；每个假设说明依据和待核实条件，不强制输出风险分级或建议清单。"
        )
    else:
        prompt += "本轮禁止推演、风险预测或分级；仅回答已经查询核验的事实。"
    return prompt

SYSTEM_PROMPT = build_system_prompt(True)


def build_correction_prompt(trend: str, evidence_summary: str) -> str:
    """结果解释/修订模板（K04 注册为 analysis.result_correction）。

    原 ground() 内联 corrective —— 抽出为单一真源，文本逐字不变。
    evidence_summary 是查询证据材料（不可信数据层），只进括号槽位。
    """
    return (
        "【结果校验】当前查询证据与你的结论不一致"
        f"（趋势：{trend}；{evidence_summary}）。"
        "请根据观察到的查询结果重新作答，不要坚持与证据冲突的判断。"
    )

# How many times the graph will ask the model to revise a contradicted
# conclusion before falling back to an evidence-based statement.
MAX_GROUND_RETRIES = 2

# P6-D：空应答加固 —— 模型偶发返回空内容时的**重试上限**（有界：最多 1 次）。
# 重试只针对空内容；网关错误/截断/工具调用一律走原路径，不被重试掩盖。
MAX_EMPTY_REPLY_RETRIES = 1
# 空应答的稳定错误码：error 文本以此为前缀，事件 summary 携带结构化字段。
EMPTY_ANSWER_CODE = "MODEL_EMPTY_ANSWER"
# P7-E：失败/无产出路径的稳定错误码（fail-loud，不静默）
NO_ANSWER_CODE = "MODEL_NO_ANSWER"
# F1-C：网关瞬时错误（超时/连接错误/HTTP 429/5xx）的**重试上限**（有界：最多
# 1 次）。4xx（鉴权/参数）与其他错误不重试；请求预算不足不多打一次；
# 两次仍失败 → 保持 MODEL_NO_ANSWER + retryable，不新造错误码、不伪装成功。
MAX_TRANSIENT_RETRIES = 1

DECLINE_CLAIMS = (
    "下降已确认",
    "已确认下降",
    "确认下降",
    "decline confirmed",
)
GROWTH_CLAIMS = (
    "增长已确认",
    "已确认增长",
    "确认增长",
    "上升已确认",
    "已确认上升",
    "确认上升",
    "growth confirmed",
)

_RESULT_ID_RE = re.compile(r'"result_id"\s*:\s*"(res-[0-9a-zA-Z_-]+)"')
_STATUS_RE = re.compile(r'"status"\s*:\s*"([a-z_]+)"')
_TOTALS_RE = re.compile(r'"totals"\s*:\s*(\{[^{}]*\})')
_PERIOD_RE = re.compile(r'"period_or_as_of"\s*:\s*(\{[^{}]*\})')


# ---------------------------------------------------------------------------
# evidence helpers
# ---------------------------------------------------------------------------

def _parse_summary(summary: str) -> dict[str, Any]:
    """Observation summaries are JSON dumps of the compact tool result.

    ToolObservation.summary truncates at 500 chars, so a payload with rows may
    arrive cut mid-object. Fall back to targeted field extraction in that case.
    """
    try:
        data = json.loads(summary)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError):
        pass

    out: dict[str, Any] = {}
    if not summary:
        return out
    m = _RESULT_ID_RE.search(summary)
    if m:
        out["result_id"] = m.group(1)
    m = _STATUS_RE.search(summary)
    if m:
        out["status"] = m.group(1)
    m = _TOTALS_RE.search(summary)
    if m:
        try:
            out["totals"] = json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    m = _PERIOD_RE.search(summary)
    if m:
        try:
            out["period_or_as_of"] = json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    return out


# A13：能构成「查询证据」的受控数据查询工具白名单（严格：status==ok 才采信）。
# list_metrics 是目录清单不是数据查询，不在此列。
_CONTROLLED_QUERY_TOOLS = frozenset({"query_metrics", "find_metric_periods"})


def _extract_result_id(summary: str) -> str | None:
    data = _parse_summary(summary)
    rid = data.get("result_id")
    if isinstance(rid, str) and rid:
        return rid
    m = _RESULT_ID_RE.search(summary or "")
    return m.group(1) if m else None


def _evidence_trend(evidence: list[dict[str, Any]]) -> str:
    """Compare metric totals across evidence rows in order.

    Returns 'up' | 'down' | 'flat' | 'mixed' | 'unknown'.
    """
    rows = [e.get("totals") or {} for e in evidence]
    rows = [r for r in rows if isinstance(r, dict) and r]
    if len(rows) < 2:
        return "unknown"
    keys = set(rows[0])
    for r in rows[1:]:
        keys &= set(r)
    if not keys:
        return "unknown"
    pos = neg = False
    for key in sorted(keys):
        vals = [r.get(key) for r in rows]
        if not all(isinstance(v, (int, float)) for v in vals):
            continue
        for a, b in zip(vals, vals[1:]):
            if b > a:
                pos = True
            elif b < a:
                neg = True
    if pos and neg:
        return "mixed"
    if pos:
        return "up"
    if neg:
        return "down"
    return "flat"


def _contradicts(content: str, trend: str) -> bool:
    if not content:
        return False
    if trend == "up":
        return any(marker in content for marker in DECLINE_CLAIMS)
    if trend == "down":
        return any(marker in content for marker in GROWTH_CLAIMS)
    return False


def _fmt_evidence(evidence: list[dict[str, Any]]) -> str:
    rows = [e.get("totals") or {} for e in evidence]
    rows = [r for r in rows if isinstance(r, dict) and r]
    if not rows:
        return "无"
    keys = sorted(set().union(*(r.keys() for r in rows)) if rows else set())
    parts = []
    for key in keys:
        vals = [r.get(key) for r in rows]
        parts.append(f"{key}: {' -> '.join(str(v) for v in vals)}")
    return "；".join(parts)


def _fallback_content(evidence: list[dict[str, Any]], trend: str) -> str:
    detail = _fmt_evidence(evidence)
    if trend == "up":
        return f"根据查询证据，指标呈上升趋势（{detail}，整数分）。原结论与证据不一致，不予确认。"
    if trend == "down":
        return f"根据查询证据，指标呈下降趋势（{detail}，整数分）。原结论与证据不一致，不予确认。"
    return "查询结论与证据不一致，已不予确认。请以查询结果为准。"


def _is_denial(obs: ToolObservation) -> bool:
    if obs.error_code in {"ACCESS_DENIED", "SCOPE_DENIED", "INVALID_RESOURCE"}:
        return True
    text = obs.summary or ""
    return "ACCESS_DENIED" in text or "SCOPE_DENIED" in text


def _is_grounded(content: str, evidence: list[dict[str, Any]]) -> bool:
    """Is this answer backed by a real query?

    A13: the system prompt says the model must answer from query
    observations and never fabricate — but until now **nothing checked
    it**. A model that answered without calling any tool got
    `status=completed` and its invented number was returned verbatim.

    Same disease as A8: a constraint written in a prompt is not a control;
    only code that checks it is a control.

    The rule has to be narrow, because a wrong refusal is worse than the
    bug it fixes:

        **an answer that states a business number needs a query behind it.**

    What counts as a "business number" is deliberately narrow: a digit
    sequence that is NOT part of a metric id (M01), a version, a date, or
    a section marker. A metric catalogue answer ("M03 is 期间净收款") has
    digits but no query — and it is legitimate.

    An answer with no number at all is left alone: refusing those would
    break the clarification path, where a number may genuinely not be
    needed.

    """
    if not content:
        return False
    if not _states_a_business_number(content):
        return True
    return bool(evidence)


_METRIC_ID_RE = re.compile(r"\bM\d{2}\b")
_VERSION_RE = re.compile(r"\bv?\d+\.\d+\.\d+\b")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SECTION_RE = re.compile(r"^\s*\d+[\.、）)]", re.MULTILINE)


def _states_a_business_number(content: str) -> bool:
    """Does the text state a business number (as opposed to ids/versions/dates)?

    The heavy lifting is subtraction: strip metric ids, version numbers,
    dates and section markers, then look for a bare number with a
    magnitude that could plausibly be a business figure.

    """
    text = content
    for pattern in (_METRIC_ID_RE, _VERSION_RE, _DATE_RE):
        text = pattern.sub(" ", text)
    text = _SECTION_RE.sub(" ", text)
    # 剩下的是「还有没有一个像业务数字的东西」
    for raw in re.findall(r"[0-9][0-9,，.]*", text):
        digits = raw.replace(",", "").replace("，", "").rstrip(".")
        if not digits:
            continue
        try:
            value = float(digits)
        except ValueError:
            continue
        # 业务金额/数量至少是两位数；「1」「2」这种更可能是序号或计数
        if value >= 10:
            return True
    return False

def _ungrounded_content(content: str) -> str:
    """The answer we return instead of an ungrounded one.

    We do not silently drop the content: the user gets told what happened
    and why, so the run is auditable. But we do not echo the fabricated
    number back — that is the whole point of the check.
    """
    return (
        "【结果校验】本次回答包含未经查询验证的数字，已不予确认。\n"
        "原因：模型未通过受控查询取得数据，答案中的数值没有证据支撑。\n"
        "请重试，或缩小问题范围后再问。"
    )

def _looks_like_question(content: str) -> bool:
    stripped = (content or "").strip()
    return stripped.endswith("？") or stripped.endswith("?") or stripped.startswith("请问")


# ---------------------------------------------------------------------------
# graph
# ---------------------------------------------------------------------------

def build_analysis_graph(
    gateway: ModelGateway,
    registry: ToolRegistry,
    checkpointer: BaseCheckpointSaver | None = None,
    *,
    system_prompt: str = SYSTEM_PROMPT,
    max_ground_retries: int = MAX_GROUND_RETRIES,
):
    """Build the observation-driven analysis graph.

    Nodes: select (model) -> act (tools) -> select ... -> ground -> finish.
    """

    def _budget(state: AnalysisState):
        ctx: RequestContext | None = state.ctx
        return ctx.budget if ctx is not None else None

    def _turn_started(state: AnalysisState) -> float:
        """Wall-clock anchor for the turn-duration cap."""
        if state.turn_started_at is None:
            state.turn_started_at = time.monotonic()
        return state.turn_started_at

    def _turn_expired(state: AnalysisState) -> bool:
        """Has the turn exceeded its wall-clock budget?

        A8: ``max_turn_duration_seconds`` used to be a number in a YAML file
        that nothing read. Now it is checked before every model call:
        a turn that has run out of time must stop, not keep calling the
        model until the gateway happens to time out.
        """
        budget = _budget(state)
        if budget is None:
            return False
        limit = getattr(budget, "max_turn_duration_seconds", 0) or 0
        if limit <= 0:
            return False
        started = _turn_started(state)
        return (time.monotonic() - started) > limit

    def _evidence_tokens(state: AnalysisState) -> int:
        """Approximate token size of the evidence handed back to the model.

        Rough on purpose: a Chinese character is roughly one token, ASCII
        roughly four characters per token. It only has to be a *bound*, and
        a bound that is roughly right is far better than no bound at all.
        """
        total = 0
        for item in state.evidence:
            text = json.dumps(item, ensure_ascii=False, default=str)
            ascii_chars = sum(1 for c in text if ord(c) < 128)
            other_chars = len(text) - ascii_chars
            total += other_chars + ascii_chars // 4
        return total

    def select(state: AnalysisState) -> dict[str, Any]:
        budget = _budget(state)
        max_requests = budget.max_model_requests_per_turn if budget else 8
        if state.model_requests >= max_requests:
            return {
                "status": "budget_exceeded",
                "error": "model request budget exceeded",
            }

        # A8: the turn wall-clock cap. Checked *before* the model call,
        # because the point of the cap is to not spend the time.
        if _turn_expired(state):
            return {
                "status": "budget_exceeded",
                "error": (
                    f"turn duration budget exceeded "
                    f"({budget.max_turn_duration_seconds}s)"
                ),
            }

        # A8: the evidence token budget. If the evidence already fills the
        # budget, another round trip cannot help — it would only add more.
        if budget is not None:
            limit = getattr(budget, "max_evidence_tokens", 0) or 0
            used = _evidence_tokens(state)
            if limit and used >= limit:
                return {
                    "status": "budget_exceeded",
                    "error": (
                        f"evidence token budget exceeded "
                        f"({used} >= {limit} tokens)"
                    ),
                }

        messages = list(state.messages)
        if not messages:
            messages.append({"role": "system", "content": system_prompt})
            # 指代消解：最近问答历史（AskIn.history 注入）置于当前问题之前
            for m in state.history or []:
                messages.append({"role": m["role"], "content": m["content"]})
            messages.append({"role": "user", "content": state.question})

        # P6-D：空应答加固 —— 模型偶发返回空内容时**有界重试一次**（同一
        # 问题、同一上下文，最多 MAX_EMPTY_REPLY_RETRIES 次）；仍空 → 明确的
        # empty_answer 状态（code=MODEL_EMPTY_ANSWER、可重试），不再静默回落
        # 成「（无回答）」。重试只针对空内容：网关错误/截断/工具调用都走原有
        # 路径，不被重试掩盖。每次尝试都是真实模型调用，耗时与用量照常计入
        # 指标；每次重试/空应答以事件落进 observations（含 retry 标记与本次
        # 调用耗时），上层可审计。
        observations = list(state.observations)
        model_requests = state.model_requests
        empty_replies = 0
        transient_failures = 0
        while True:
            call_started = time.perf_counter()
            reply = gateway.respond(messages, registry.schemas())
            model_requests += 1
            call_ms = (time.perf_counter() - call_started) * 1000.0

            if not reply.ok:
                # F1-C：**瞬时错误**（超时/连接错误/HTTP 429/5xx）有界重试 1 次；
                # 4xx（鉴权/参数）与其他错误不重试 —— 那是真实失败，重试只会
                # 掩盖它。重试前校验请求预算（不足则不多打一次）；每次重试写
                # 观测事件（retry/reason/attempt/duration_ms）并计入
                # model_requests；两次仍失败 → 保持 MODEL_NO_ANSWER + retryable
                # （不新造错误码、不伪装成功）。
                reason = classify_transient_error(reply.error)
                attempt = model_requests - state.model_requests
                will_retry = (
                    reason is not None
                    and transient_failures < MAX_TRANSIENT_RETRIES
                    and model_requests < max_requests
                )
                # 瞬时失败无论重试与否都落一条事件（决定重试/终止都可审计），
                # 与空应答路径的事件口径一致；非瞬时（4xx/未知）不写事件。
                if reason is not None:
                    observations.append(
                        {
                            "call_id": f"model-retry-{model_requests}",
                            "tool": "model_reply",
                            "status": "retry" if will_retry else "failed",
                            "summary": json.dumps(
                                {
                                    "retry": will_retry,
                                    "reason": reason,
                                    "attempt": attempt,
                                    "error_code": NO_ANSWER_CODE,
                                    "retryable": True,
                                },
                                ensure_ascii=False,
                            ),
                            "error_code": None if will_retry else NO_ANSWER_CODE,
                            "duration_ms": round(call_ms, 3),
                        }
                    )
                if not will_retry:
                    return {
                        "messages": messages,
                        "observations": observations,
                        "model_requests": model_requests,
                        "status": "failed",
                        # P7-E：失败也必须 fail-loud —— error 兜底文案 + 稳定错误码
                        "error": reply.error or "模型请求失败（未返回任何内容）",
                        "error_code": NO_ANSWER_CODE,
                        "retryable": True,
                    }
                transient_failures += 1
                continue

            if reply.tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": reply.content,
                        "tool_calls": reply.tool_calls,
                    }
                )
                return {
                    "messages": messages,
                    "observations": observations,
                    "model_requests": model_requests,
                }

            content = (reply.content or "").strip()
            if content:
                break

            # 空内容：先记事件（retry 标记 + 本次调用耗时），再决定是否重试。
            # 请求预算不允许再调一次时如实终止，不多打一次模型。
            empty_replies += 1
            will_retry = (
                empty_replies <= MAX_EMPTY_REPLY_RETRIES
                and model_requests < max_requests
            )
            observations.append(
                {
                    "call_id": f"model-empty-{model_requests}",
                    "tool": "model_reply",
                    "status": "retry" if will_retry else "empty_answer",
                    "summary": json.dumps(
                        {
                            "retry": will_retry,
                            "error_code": EMPTY_ANSWER_CODE,
                            "retryable": True,
                            "empty_replies": empty_replies,
                        },
                        ensure_ascii=False,
                    ),
                    "error_code": None if will_retry else EMPTY_ANSWER_CODE,
                    "duration_ms": round(call_ms, 3),
                }
            )
            if not will_retry:
                return {
                    "messages": messages,
                    "observations": observations,
                    "model_requests": model_requests,
                    "status": "empty_answer",
                    "error": (
                        f"{EMPTY_ANSWER_CODE}：模型返回空内容（已自动重试 "
                        f"{max(empty_replies - 1, 0)} 次仍为空）；"
                        "可重试，或换个问法"
                    ),
                    "error_code": EMPTY_ANSWER_CODE,
                    "retryable": True,
                }

        # A15: the provider stopped at the token cap, so the answer is
        # **half an answer** — the tail sections were never written.
        #
        # The old code returned it as if it were complete: the user saw
        # a summary and a table and no explanation of what was missing.
        # A half answer is not an answer — say so.
        if reply.truncated:
            return {
                "messages": messages,
                "observations": observations,
                "model_requests": model_requests,
                "status": "truncated",
                "error": (
                    "回答被模型输出上限截断，未能生成完整内容；"
                    "请缩小问题范围后重试"
                ),
            }

        messages.append({"role": "assistant", "content": content})
        return {
            "messages": messages,
            "observations": observations,
            "model_requests": model_requests,
            "content": content,
        }

    def act(state: AnalysisState) -> dict[str, Any]:
        ctx: RequestContext | None = state.ctx
        if ctx is None:
            return {"status": "failed", "error": "missing RequestContext"}

        last = state.messages[-1] if state.messages else {}
        tool_calls = list(last.get("tool_calls") or [])

        messages = list(state.messages)
        observations = list(state.observations)
        result_refs = list(state.result_refs)
        evidence = list(state.evidence)
        status = state.status
        error = state.error

        for tc in tool_calls:
            fn = tc.get("function") or {}
            name = fn.get("name") or ""
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            except json.JSONDecodeError:
                args = {}
            if not isinstance(args, dict):
                args = {}
            call_id = tc.get("id") or ""

            obs = registry.invoke(name, args, ctx, call_id)
            observations.append(
                {
                    "call_id": obs.call_id,
                    "tool": obs.tool,
                    "status": obs.status,
                    "summary": obs.summary,
                    "error_code": obs.error_code,
                }
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id or name,
                    "name": name,
                    "content": obs.summary,
                }
            )

            if obs.status == "ok":
                rid = _extract_result_id(obs.summary)
                if rid:
                    result_refs.append(rid)
                parsed = _parse_summary(obs.summary)
                if "totals" in parsed or name in _CONTROLLED_QUERY_TOOLS:
                    # A13：「有查询在背后」= 受控数据查询算出的结果。
                    # query_metrics 摘要带 totals；反向找数（find_metric_periods）
                    # 的摘要没有 totals，但它同样是**受控查询** ——
                    # 只认 totals 会把「模型没顺手多调一次 query_metrics」的
                    # 合法答案误判成 ungrounded（holdout-002 实测：模型调了
                    # find_metric_periods 仍被拒答）。白名单严格限定这两件
                    # 受控查询工具；什么工具都没调仍然拒答（A13 强度不变）。
                    evidence.append(
                        {
                            "result_id": rid,
                            "status": parsed.get("status"),
                            "totals": parsed.get("totals"),
                            "period_or_as_of": parsed.get("period_or_as_of"),
                        }
                    )

            if obs.status == "rejected" and obs.error_code == "BUDGET_EXCEEDED":
                status = "budget_exceeded"
                error = obs.summary
                break
            if obs.status in {"error", "rejected"} and _is_denial(obs):
                status = "denied"
                error = obs.summary
                break

        return {
            "messages": messages,
            "observations": observations,
            "result_refs": result_refs,
            "evidence": evidence,
            "status": status,
            "error": error,
        }

    def ground(state: AnalysisState) -> dict[str, Any]:
        content = state.content or ""
        trend = _evidence_trend(state.evidence)

        if not _contradicts(content, trend):
            # LangGraph requires every node to update at least one key
            return {"step": state.step + 1}

        if state.ground_retries < max_ground_retries:
            # K04：结果解释走注册模板（analysis.result_correction，单一真源）
            corrective = render_template(
                "analysis.result_correction",
                {"trend": trend, "evidence_summary": _fmt_evidence(state.evidence)},
            ).text
            return {
                "messages": state.messages + [{"role": "user", "content": corrective}],
                "content": None,
                "ground_retries": state.ground_retries + 1,
            }

        return {
            "content": _fallback_content(state.evidence, trend),
            "ground_retries": state.ground_retries + 1,
        }

    def finish(state: AnalysisState) -> dict[str, Any]:
        status = state.status
        if status == "running":
            content = state.content or ""
            if _looks_like_question(content) and not state.evidence:
                status = "needs_clarification"
            elif not _is_grounded(content, state.evidence):
                # A13: the answer states a number but no tool observation
                # backs it. The number is invented — refuse the turn
                # instead of returning it.
                status = "ungrounded"
                return {
                    "status": status,
                    "content": _ungrounded_content(content),
                    "error": (
                        "答案包含未经查询验证的数字，已拒绝返回；"
                        "请重试或缩小问题范围"
                    ),
                    "error_code": 'ANSWER_WITHOUT_QUERY_EVIDENCE',
                    "retryable": False,
                }
            else:
                status = "completed"
        # P7-E fail-loud 兜底：任何最终答案为空都必须给稳定错误码 + 可重试，
        # 不再让 failed/无产出路径静默出「（无回答）」。
        if not (state.content or "").strip():
            if status in ("completed", "running"):
                return {
                    "status": "empty_answer",
                    "error": (
                        f"{EMPTY_ANSWER_CODE}：模型未产出答案内容；"
                        "可重试，或换个问法"
                    ),
                    "error_code": EMPTY_ANSWER_CODE,
                    "retryable": True,
                }
            return {
                "status": status,
                "error": state.error or f"{NO_ANSWER_CODE}：本次未产出答案；可重试",
                "error_code": state.error_code or NO_ANSWER_CODE,
                "retryable": True,
            }
        return {"status": status}

    def route_after_select(state: AnalysisState) -> str:
        if state.status != "running":
            return "finish"
        last = state.messages[-1] if state.messages else {}
        if last.get("role") == "assistant" and last.get("tool_calls"):
            return "act"
        return "ground"

    def route_after_act(state: AnalysisState) -> str:
        if state.status != "running":
            return "finish"
        return "select"

    def route_after_ground(state: AnalysisState) -> str:
        if state.content is None and state.status == "running":
            return "select"
        return "finish"

    workflow = StateGraph(AnalysisState)
    workflow.add_node("select", select)
    workflow.add_node("act", act)
    workflow.add_node("ground", ground)
    workflow.add_node("finish", finish)
    workflow.add_edge(START, "select")
    workflow.add_conditional_edges(
        "select",
        route_after_select,
        {"act": "act", "ground": "ground", "finish": "finish"},
    )
    workflow.add_conditional_edges(
        "act",
        route_after_act,
        {"select": "select", "finish": "finish"},
    )
    workflow.add_conditional_edges(
        "ground",
        route_after_ground,
        {"select": "select", "finish": "finish"},
    )
    workflow.add_edge("finish", END)
    return workflow.compile(checkpointer=checkpointer)


def run_analysis(
    gateway: ModelGateway,
    registry: ToolRegistry,
    *,
    ctx: RequestContext,
    question: str,
    checkpointer: BaseCheckpointSaver | None = None,
    system_prompt: str = SYSTEM_PROMPT,
    max_ground_retries: int = MAX_GROUND_RETRIES,
    thread_id: str | None = None,
    history: list[dict[str, str]] | None = None,
    semantic_model: Any | None = None,
    catalog: Any | None = None,
    fewshot: Any | None = None,
) -> dict[str, Any]:
    """Run one analysis turn. Returns the final AnalysisState as a dict.

    history（指代消解，T04）：最近几轮问答，注入到 system 之后、当前问题之前，
    让"那退款呢"这类指代可解析。只读上下文，不参与工具校验。

    semantic_model（M1-S02）：传入活动语义模型时，业务词发现先行 ——
    同名异义/未识别词在**模型之前**澄清（模型没有机会提交 view/SQL）；
    未匹配给「能力未提供」。不传则行为不变（零漂移）。
    """
    if semantic_model is not None:
        from .asset_discovery import discover_assets, format_clarification

        discovery = discover_assets(
            question, ctx, semantic_model, catalog=catalog, fewshot=fewshot
        )
        if discovery.status != "matched":
            return {
                "question": question,
                "status": "needs_clarification",
                "content": format_clarification(discovery),
                "evidence": [],
                "error": None,
                "discovery_status": discovery.status,
            }
    graph = build_analysis_graph(
        gateway,
        registry,
        checkpointer,
        system_prompt=system_prompt,
        max_ground_retries=max_ground_retries,
    )
    initial: dict[str, Any] = {
        "question": question,
        "ctx": ctx,
        "history": [
            {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
            for m in (history or [])
            if m.get("role") in ("user", "assistant") and m.get("content")
        ][:6],
    }
    config: dict[str, Any] = {"recursion_limit": 100}
    if thread_id is not None or checkpointer is not None:
        config["configurable"] = {"thread_id": thread_id or "analysis-run"}
    final = graph.invoke(initial, config)
    return dict(final)
