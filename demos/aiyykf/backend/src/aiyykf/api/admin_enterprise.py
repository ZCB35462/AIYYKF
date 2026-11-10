"""P6-A：后台企业主题/指标只读 API（管理端视图）。

- GET /api/admin/enterprise/subjects
    16 主题：{subject, name, grain, rows(可查行数),
              metrics:[{id,label,unit,time_field,agg,derived,source_table,authoritative}],
              dimensions,publishable(成熟度),limitations}
- GET /api/admin/enterprise/subjects/{subject}/sample?limit=5
    脱敏样例行：金额保持整数分并标注单位；姓名/电话/邮箱等敏感列直接剔除。

数据直接读 analysis.enterprise_query 的 SUBJECTS / NON_AUTHORITATIVE_TABLES /
TABLE_COLUMNS（列白名单），**不建配置表**。
安全边界：
- 鉴权复用现有 admin 链（session + CSRF + publish_config）；
- source_table 等物理表名**仅后台管理员可见**（本接口即后台面，不外溢到前台）；
- 样例值再过一层邮箱/手机号掩码（列剔除之外的兜底）；
- 标识符只来自常量表（SUBJECTS/TABLE_COLUMNS），用户输入只做查表，不进 SQL 拼接。
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Cookie, Header, Query
from fastapi.responses import JSONResponse

from ..analysis.enterprise_query import (
    NON_AUTHORITATIVE_TABLES,
    SUBJECTS,
    TABLE_COLUMNS,
    _resolve_source_db,
)
from ..core.audit import AuditLog
from ..core.identity import AccessDenied, AccountStore, authorize

SESSION_COOKIE = "session"

# 列级脱敏：姓名/联系方式/证件/地址等直接剔除（编号列安全保留）
_SENSITIVE_COLUMN_RE = re.compile(
    r"姓名|名字|曾用名|手机|电话|邮箱|邮件|身份证|证件|联系人|地址|住址|性别|生日|出生"
)
# 人名列（不带“编号”后缀的角色列视为人名）
_PERSON_ROLE_RE = re.compile(r"(?:审批人|报告人|负责人|招聘负责人|操作人|创建人|申请人|对接人)$")

# 值级兜底掩码（列剔除之外）
_EMAIL_VALUE_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_VALUE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")


def _err(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "trace_id": secrets.token_hex(8),
                "retryable": False,
            }
        },
    )


def _mask_value(value: Any) -> Any:
    if isinstance(value, str):
        return _PHONE_VALUE_RE.sub("[已脱敏]", _EMAIL_VALUE_RE.sub("[已脱敏]", value))
    return value


def _safe_columns(table: str, actual: list[str]) -> list[str]:
    """列白名单 ∩ 实际列，再剔敏感列/人名列。"""
    whitelist = TABLE_COLUMNS.get(table)
    out: list[str] = []
    for col in actual:
        if whitelist is not None and col not in whitelist:
            continue
        if _SENSITIVE_COLUMN_RE.search(col):
            continue
        if _PERSON_ROLE_RE.search(col):
            continue
        out.append(col)
    return out


def _open(db_path: Path | str | None) -> sqlite3.Connection | None:
    try:
        resolved = Path(db_path) if db_path else _resolve_source_db(None, None)
        conn = sqlite3.connect(str(resolved))
        conn.row_factory = sqlite3.Row
        return conn
    except Exception:  # noqa: BLE001 — 数据集缺失是常态，调用方降级为 0 行
        return None


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _count_rows(conn: sqlite3.Connection | None, table: str) -> int:
    if conn is None:
        return 0
    try:
        if not _table_exists(conn, table):
            return 0
        return int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
    except Exception:  # noqa: BLE001
        return 0


def build_admin_enterprise_router(
    store: AccountStore,
    audit: AuditLog,
    enterprise_db: Path | str | None = None,
) -> APIRouter:
    """企业主题/指标只读视图（后台）。enterprise_db 供测试注入；缺省走企业演示库解析。"""
    router = APIRouter(prefix="/api/admin/enterprise", tags=["admin-enterprise"])

    def _authorized(session: str | None, x_csrf_token: str | None):
        # 与 admin_settings 同一条鉴权链：session + CSRF + publish_config
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        sess = store.get_session(session)
        if (
            not sess
            or not x_csrf_token
            or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
        ):
            raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")
        authorize(identity, "publish_config")
        return identity

    @router.get("/subjects")
    def list_subjects(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        conn = _open(enterprise_db)
        try:
            subjects: list[dict[str, Any]] = []
            for sid, spec in SUBJECTS.items():
                tables = sorted({m.table for m in spec.metrics.values()})
                rows_count = sum(_count_rows(conn, t) for t in tables)
                metrics = [
                    {
                        "id": m.id,
                        "label": m.label,
                        "unit": m.unit,
                        "time_field": m.time_field,
                        "agg": m.agg,
                        "derived": m.derived,
                        # 物理表名仅后台可见（本接口即后台面）
                        "source_table": m.table,
                        "authoritative": m.table not in NON_AUTHORITATIVE_TABLES,
                    }
                    for m in spec.metrics.values()
                ]
                all_auth = all(m["authoritative"] for m in metrics)
                limitations: list[str] = []
                if not all_auth:
                    limitations.append(
                        "部分来源表为非权威来源（P0 判定），不可作权威对账来源，仅展示/质量用"
                    )
                if rows_count == 0:
                    limitations.append("当前数据集无可查行（数据集未生成或该主题为空）")
                subjects.append(
                    {
                        "subject": sid,
                        "name": spec.name,
                        "grain": spec.grain,
                        "rows": rows_count,
                        "metrics": metrics,
                        "dimensions": [
                            {"id": d, "label": col} for d, col in spec.dimensions.items()
                        ],
                        # 成熟度：全部来源权威 → authoritative；否则 reference_only
                        "publishable": "authoritative" if all_auth else "reference_only",
                        "limitations": limitations,
                    }
                )
        finally:
            if conn is not None:
                conn.close()
        return JSONResponse(
            status_code=200,
            content={"count": len(subjects), "subjects": subjects},
        )

    @router.get("/subjects/{subject}/sample")
    def subject_sample(
        subject: str,
        limit: int = Query(default=5, ge=1, le=50),
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        spec = SUBJECTS.get(subject)
        if spec is None:
            return _err("UNKNOWN_SUBJECT", f"未知主题: {subject}", 404)

        table = next(iter(spec.metrics.values())).table
        conn = _open(enterprise_db)
        try:
            columns: list[str] = []
            rows: list[dict[str, Any]] = []
            if conn is not None and _table_exists(conn, table):
                actual = [
                    r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()
                ]
                columns = _safe_columns(table, actual)
                if columns:
                    select = ", ".join(f'"{c}"' for c in columns)
                    fetched = conn.execute(
                        f'SELECT {select} FROM "{table}" LIMIT ?', (int(limit),)
                    ).fetchall()
                    rows = [
                        {c: _mask_value(row[c]) for c in columns} for row in fetched
                    ]
        finally:
            if conn is not None:
                conn.close()

        # 单位标注：金额保持整数分，不换算（单位随指标定义）
        units = {
            (m.column or m.id): m.unit
            for m in spec.metrics.values()
            if m.table == table
        }
        unit_notes: list[str] = []
        if any(u == "cent" for u in units.values()):
            unit_notes.append("金额字段为整数分（cent），保持原值未换算")
        return JSONResponse(
            status_code=200,
            content={
                "subject": subject,
                "name": spec.name,
                # 物理表名仅后台可见
                "source_table": table,
                "limit": int(limit),
                "columns": columns,
                "rows": rows,
                "units": units,
                "unit_notes": unit_notes,
                "notes": ["敏感列（姓名/电话/邮箱等）已剔除；字符串值过邮箱/手机号掩码"],
            },
        )

    return router
