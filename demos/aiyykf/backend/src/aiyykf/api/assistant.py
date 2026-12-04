"""P4-D：统一企业助手 HTTP 入口（受控、零泄漏）。

enterprise_assistant.answer() 已把「规则路由 + 数据/知识双块 + 汇总」做成
确定性编排；本模块只做三件事：

1. **受控入口**：POST /api/assistant/ask —— 登录 + CSRF 与 analysis 接口
   同一条鉴权链（同一个 AccountStore/Session/AuditLog，不新建第二套）。
2. **分别判权**：数据侧 run_analysis + data_scopes、知识侧 doc_scopes 由
   编排层独立判定；单侧失败不拖垮另一侧（partial 语义原样透传）。
3. **零泄漏投影**：响应只出结构化块 —— SQL / 物理表名 / 绝对路径 / 凭据
   一律不出现；错误只给 code 与安全文案，不给堆栈。

数值原样透传：不补 0、不加工、不改单位 —— 全部来自受控查询/授权语料。
约束：不改 retail DM/compiler。
"""

from __future__ import annotations

import re
import secrets
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Cookie, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..analysis.enterprise_assistant import answer as run_assistant_answer
from ..core.audit import AuditLog, log_error_response
from ..core.identity import AccessDenied, AccountStore

SESSION_COOKIE = "session"

# --- 零泄漏清洗 -----------------------------------------------------------
#
# 响应里任何字符串都过这一层：绝对路径、物理表名、SQL、凭据键值一律替换为
# 占位符。错误文案同理 —— 只有 code 与安全说明能出站，异常细节不外溢。

_PATH_RE = re.compile(
    r"[A-Za-z]:[\\/][^\s\"'，。；：）)]*"
    r"|/(?:home|Users|var|tmp|opt|mnt|data|srv|proc)/[^\s\"'，。；：）)]*"
)
_CREDENTIAL_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|authorization|credential)"
    r"\s*[:=]\s*[^\s,;，。]+"
)
_SQL_STMT_RE = re.compile(
    r"(?is)\b(?:select|insert\s+into|update\s+\w|delete\s+from|drop\s+table|pragma|create\s+table)\b[^。！？\n]*"
)
_TABLE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:ods|dwd|dws|ads|dim|ent|dm)_[A-Za-z0-9_]+"
    r"|(?<![A-Za-z0-9_])(?:cash_events|inventory_events|sqlite_master|app_meta|accounts|sessions|dataset_manifest)(?![A-Za-z0-9_])"
)
_LONG_TOKEN_RE = re.compile(r"[A-Za-z0-9_\-]{40,}")


def _scrub_text(value: str) -> str:
    """单个字符串出站前的清洗：路径/凭据/SQL/表名/长令牌全部占位。"""
    out = _PATH_RE.sub("[路径已省略]", value)
    out = _CREDENTIAL_RE.sub("[凭据已省略]", out)
    out = _SQL_STMT_RE.sub("[SQL已省略]", out)
    out = _TABLE_RE.sub("[表名已省略]", out)
    out = _LONG_TOKEN_RE.sub("[已省略]", out)
    return out


def _scrub(value: Any) -> Any:
    """深度清洗：dict/list 递归，字符串过 _scrub_text，其余原样。"""
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, dict):
        return {str(k): _scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    return value


class AssistantAskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1)
    # 显式数据请求（无自然语言映射的确定性入口）；意图仍由受控词表约束
    data_request: dict[str, Any] | None = None


def _err(code: str, message: str, status: int) -> JSONResponse:
    """错误体：code + 安全文案；不带堆栈、不带异常细节。返回前落服务端日志。"""
    body = {
        "error": {
            "code": code,
            "message": _scrub_text(str(message)),
            "trace_id": secrets.token_hex(8),
            "retryable": False,
            "safe_details": {},
        }
    }
    log_error_response(body)
    return JSONResponse(status_code=status, content=body)


def build_assistant_router(store: AccountStore, audit: AuditLog) -> APIRouter:
    """助手路由工厂：与 analysis 同一条鉴权链（store/session/audit 复用）。"""
    router = APIRouter(prefix="/api/assistant", tags=["assistant"])

    def _identity(session: str | None):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        return identity

    def _corpus_dir(request: Request) -> Path:
        path = getattr(request.app.state, "corpus_dir", None)
        if path:
            return Path(path)
        from ..core.assets import corpus_dir

        return corpus_dir()

    @router.post("/ask")
    def assistant_ask(
        payload: AssistantAskIn,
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
            # 端点只要求登录+CSRF；数据/知识侧各自判权（run_analysis+data_scopes
            # / doc_scopes），单侧无权限由编排层降级为 partial，不整体拒绝。

            from ..core.contracts import RequestContext
            from ..core.policy import policy_budget

            trace_id = secrets.token_hex(8)
            ctx = RequestContext(
                identity=identity,
                release_id=None,
                trace_id=trace_id,
                budget=policy_budget(),
            )
            # H1-A：企业主题查询必须用**企业演示库**（ent_* 表在
            # assets/enterprise-demo/data/enterprise-demo.sqlite）——
            # 不把零售业务库传下去；显式 enterprise_db_path（默认 None）
            # 供测试注入，None 时由 enterprise_query._resolve_source_db 默认解析。
            database_path = getattr(request.app.state, "enterprise_db_path", None)
            started = time.perf_counter()
            try:
                result = run_assistant_answer(
                    payload.question,
                    ctx,
                    data_request=payload.data_request,
                    database_path=database_path,
                    corpus_dir=_corpus_dir(request),
                    # 零售指标（受治理指标目录）唯一数据源；与企业库分离（H1-A）
                    business_db_path=getattr(request.app.state, "business_db_path", None),
                    dataset_id=getattr(request.app.state, "dataset_id", None),
                )
            except Exception:  # noqa: BLE001 — 编排异常只回 code，不回堆栈
                return _err("ASSISTANT_EXECUTION_ERROR", "助手执行失败", 500)

            if result.status == "unsupported":
                return _err("UNSUPPORTED_TOPIC", "无匹配的受控数据/知识意图", 400)

            data_block = _scrub(result.data)
            knowledge_block = _scrub(result.knowledge)
            subtask_runs = [
                {
                    "side": side,
                    "run_id": (block or {}).get("run_id"),
                    "status": (block or {}).get("status"),
                }
                for side, block in (("data", data_block), ("knowledge", knowledge_block))
                if block is not None
            ]
            body = {
                "answer_run_id": result.answer_run_id,
                "status": result.status,
                "blocks": {"data": data_block, "knowledge": knowledge_block},
                "limitations": _scrub(list(result.limitations)),
                "subtask_runs": subtask_runs,
            }
            audit.record(
                action="assistant.ask",
                user_id=identity.user_id,
                trace_id=trace_id,
                outcome=result.status,
                safe_details={"task_type": result.route.task_type},
                latency_ms=(time.perf_counter() - started) * 1000.0,
            )
            return JSONResponse(status_code=200, content=body)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

    return router
