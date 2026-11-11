"""Admin datasets API（计划 /admin/datasets）：生成任务执行、取消意图、校验报告、激活。

- 生成：JobStore 单任务状态机（T03）+ 后台线程执行同步造数核心；不引入队列平台。
- 取消：仅记录意图（cancel_requested），收到终态才落 cancelled；迟到成功被拒绝。
- 校验：生成完成后立即跑独立校验器，报告存候选目录 validation.json。
- 激活：候选目录存在且校验通过才可激活；写 runtime_config(active_dataset) 并
  立即切换 app.state 数据集指向（每请求读取，新查询即生效）。
"""

from __future__ import annotations

import json
import re
import secrets
import threading
from pathlib import Path

from fastapi import APIRouter, Cookie, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..core.audit import AuditLog
from ..core.identity import AccountStore, AccessDenied, authorize
from ..core.runtime_config import RuntimeConfigStore
from ..data.generator import GeneratorConfig, generate
from ..data.jobs import BusyError, Job, JobStore
from ..data.validators import validate_dataset

SESSION_COOKIE = "session"

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

# 图09 场景网格：勾选单一场景时用该场景模板，否则用零售演示故事模板。
_SCENARIO_TEMPLATES = {
    "S01": "S01-normal",
    "S02": "S02-stockout",
    "S03": "S03-cross-period-refund",
    "S04": "S04-refund-only",
    "S05": "S05-return-pending",
    "S06": "S06-transfer-in-transit",
    "S07": "S07-count-damage",
    "S08": "S08a-supplier-return",
    "S09": "S09a-cancel-paid",
}


class CreateJobIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    dataset_name: str
    seed: int | None = None
    scenarios: list[str] | None = None


class ActivateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str


def _err(code: str, message: str, status: int, **extra) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "trace_id": secrets.token_hex(8),
                "retryable": False,
                "safe_details": extra,
            }
        },
    )


def _template_for(scenarios: list[str] | None) -> str:
    ids = [s.upper()[:3] for s in (scenarios or []) if s]
    if len(ids) == 1 and ids[0] in _SCENARIO_TEMPLATES:
        return _SCENARIO_TEMPLATES[ids[0]]
    return "retail-demo-v1"


def build_admin_datasets_router(
    store: AccountStore,
    audit: AuditLog,
    job_store: JobStore,
    runtime_config: RuntimeConfigStore,
    root: Path,
    on_activate,
) -> APIRouter:
    router = APIRouter(prefix="/api/admin/datasets", tags=["admin-datasets"])

    def _authorized(
        session: str | None, x_csrf_token: str | None
    ):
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

    def _candidate_dir(name: str) -> Path:
        return root / "var" / name

    def _write_report(job: Job, report_ok: bool, issues: list[str]) -> None:
        if not job.candidate_id:
            return
        out = _candidate_dir(job.candidate_id) / "validation.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps({"ok": report_ok, "issues": issues}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )

    def _write_detailed_report(job: Job, report) -> None:
        """写规则化校验报告（T42）：按规则编号分组 + 分级统计 + 质量分。

        旧报告只有一串 issues 字符串；新报告每条发现都带规则编号、
        严重级别、分类和"为什么要有这条规则"（rationale）——
        这才让"数据质量"可审计，而不是一个 bool。
        """
        if not job.candidate_id:
            return
        out = _candidate_dir(job.candidate_id) / "validation.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        grouped: dict[str, dict] = {}
        for finding in report.findings:
            entry = grouped.setdefault(
                finding.code,
                {
                    "code": finding.code,
                    "name": finding.name,
                    "severity": finding.severity,
                    "category": finding.category,
                    "rationale": finding.rationale,
                    "count": 0,
                    "details": [],
                },
            )
            entry["count"] += finding.count
            if len(entry["details"]) < 20:
                entry["details"].append(finding.detail)
        out.write_text(
            json.dumps(
                {
                    "ok": report.ok,
                    "issues": report.issues,
                    "score": report.score(),
                    "severity_counts": report.severity_counts(),
                    "blocking_codes": report.blocking_codes(),
                    "rules_version": report.rules_version,
                    "rules": list(grouped.values()),
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )

    def _run_job(job: Job, dataset_name: str, seed: int, template: str) -> None:
        """后台线程：阶段推进 + 阶段间响应取消意图。"""
        try:
            job.state = "running"
            job.phase = "main_data"
            job.revision += 1
            if job.cancel_requested:
                job_store.finish(job.job_id, state="cancelled")
                return

            job.phase = "events"
            job.total_units = 3
            job.completed_units = 1
            manifest = generate(
                GeneratorConfig(
                    seed=seed, schema_version="v1", template_version=template
                ),
                _candidate_dir(dataset_name),
            )
            job.candidate_id = dataset_name
            job.phase = "snapshot"
            job.completed_units = 2
            job.revision += 1
            if job.cancel_requested:
                job_store.finish(job.job_id, state="cancelled")
                return

            job.phase = "validation"
            report = validate_dataset(manifest.database_path)
            _write_detailed_report(job, report)
            job.completed_units = 3
            if not report.ok:
                job_store.finish(
                    job.job_id,
                    state="failed",
                    error=f"独立校验未通过：{'; '.join(report.issues[:3])}",
                )
                return
            job_store.finish(job.job_id, state="succeeded")
        except Exception as exc:  # 任何失败都必须落到显式终态
            job_store.finish(job.job_id, state="failed", error=str(exc)[:200])

    @router.post("/jobs", status_code=202)
    def create_job(
        payload: CreateJobIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        name = payload.dataset_name.strip()
        if not _NAME_RE.match(name):
            return _err("BAD_NAME", "数据集名称仅允许字母数字与 - _", 400)

        try:
            job, created = job_store.submit(payload.request_id)
        except BusyError as exc:
            return _err(
                "BUSY", "已有生成任务在运行", 409, active_job_id=exc.active_job_id
            )
        if created:
            template = _template_for(payload.scenarios)
            seed = payload.seed if payload.seed is not None else 20261024
            thread = threading.Thread(
                target=_run_job,
                args=(job, name, seed, template),
                daemon=True,
            )
            thread.start()
        audit.record(
            action="datasets.job.create",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="accepted" if created else "idempotent",
            safe_details={"dataset_name": name, "job_id": job.job_id},
        )
        return JSONResponse(status_code=202, content=job.view())

    @router.get("/jobs/{job_id}")
    def get_job(
        job_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            _identity = store.identity_for_session(session)
            if _identity is None:
                raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)
        job = job_store.get(job_id)
        if job is None:
            return _err("NOT_FOUND", "任务不存在", 404)
        return JSONResponse(status_code=200, content=job.view())

    @router.post("/jobs/{job_id}/cancel", status_code=202)
    def cancel_job(
        job_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        try:
            job = job_store.request_cancel(job_id)
        except KeyError:
            return _err("NOT_FOUND", "任务不存在", 404)
        audit.record(
            action="datasets.job.cancel",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="intent" if job.cancel_requested else job.state,
            safe_details={"job_id": job_id},
        )
        return JSONResponse(status_code=202, content=job.view())

    @router.get("/jobs/{job_id}/report")
    def job_report(
        job_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            _identity = store.identity_for_session(session)
            if _identity is None:
                raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)
        job = job_store.get(job_id)
        if job is None or not job.candidate_id:
            return _err("NOT_FOUND", "校验报告不存在", 404)
        report_path = _candidate_dir(job.candidate_id) / "validation.json"
        if not report_path.is_file():
            return _err("NOT_FOUND", "校验报告尚未产出", 404)
        return JSONResponse(
            status_code=200,
            content=json.loads(report_path.read_text(encoding="utf-8")),
        )

    @router.post("/activate")
    def activate(
        payload: ActivateIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        name = payload.dataset_id.strip()
        if not _NAME_RE.match(name):
            return _err("BAD_NAME", "数据集名称仅允许字母数字与 - _", 400)
        db = _candidate_dir(name) / "business.sqlite"
        if not db.is_file():
            return _err("NOT_FOUND", "候选数据集不存在，先生成再激活", 404)
        report = validate_dataset(db)
        if not report.ok:
            # 激活被拒时要说清是哪条规则挡住了 —— 规则编号 + 理由 + 级别。
            # "候选未通过独立校验"没有可操作性，"QR-REF-001 孤儿退款会让净收款虚高"才有。
            blocking = [
                {
                    "code": f.code,
                    "name": f.name,
                    "severity": f.severity,
                    "category": f.category,
                    "rationale": f.rationale,
                    "detail": f.detail,
                }
                for f in report.findings
                if f.blocks_activation
            ]
            return _err(
                "VALIDATION_FAILED",
                f"候选未通过独立校验（{len(blocking)} 条 blocker 级规则不通过），不能激活",
                400,
                issues=report.issues[:5],
                blocking_codes=report.blocking_codes(),
                blocking_rules=blocking[:5],
                score=report.score(),
                severity_counts=report.severity_counts(),
            )
        runtime_config.set("active_dataset", name, updated_by=identity.user_id)
        # 立即切换当前进程的数据集指向（每请求读取 app.state）
        on_activate(db, name)
        audit.record(
            action="datasets.activate",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"dataset_id": name},
        )
        return JSONResponse(status_code=200, content={"dataset_id": name})


    @router.get("/inventory")
    def dataset_inventory(
        request: Request,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """L1：数据集真实清单（只读）—— 零售（当前激活）+ 企业演示集。

        数值来源：manifest（导入台账）+ sqlite 实际统计；缺库时 present=false，
        数值留 null —— 不编造。窗口为 sqlite 中日期列的实测覆盖区间。
        """
        try:
            _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        def _sqlite_stats(db_path) -> dict:
            import re as _re
            import sqlite3

            stats = {
                "sqlite_present": bool(db_path) and Path(str(db_path)).is_file(),
                "tables": None,
                "rows_total": None,
                "window": None,
            }
            if not stats["sqlite_present"]:
                return stats
            conn = sqlite3.connect(str(db_path))
            try:
                names = [
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' "
                        "AND name NOT LIKE '%_quarantine' AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                ]
                stats["tables"] = len(names)
                total = 0
                lo: str | None = None
                hi: str | None = None
                for table in names:
                    total += int(
                        conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                    )
                    cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
                    for col in cols:
                        if not (_re.search(r"日期$|时间$|时间戳$|_at$", col)):
                            continue
                        row = conn.execute(
                            f'SELECT MIN("{col}"), MAX("{col}") FROM "{table}" '
                            f'WHERE "{col}" GLOB ?',
                            ("[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*",),
                        ).fetchone()
                        if row and row[0]:
                            lo = row[0][:10] if lo is None else min(lo, row[0][:10])
                        if row and row[1]:
                            hi = row[1][:10] if hi is None else max(hi, row[1][:10])
                stats["rows_total"] = total
                if lo and hi:
                    stats["window"] = {"start": lo, "end": hi}
            finally:
                conn.close()
            return stats

        # ---- 零售（当前激活数据集） ----
        retail_db = getattr(request.app.state, "business_db_path", None)
        retail_stats = _sqlite_stats(retail_db)
        retail = {
            "dataset_id": getattr(request.app.state, "dataset_id", None),
            "tables": retail_stats["tables"],
            "rows": retail_stats["rows_total"],
            "window": retail_stats["window"],
            "sqlite_present": retail_stats["sqlite_present"],
            "generated_at": None,
        }

        # ---- 企业演示集（manifest 台账 + sqlite 实测） ----
        from ..analysis.enterprise_query import _resolve_source_db

        enterprise_db = None
        try:
            resolved = _resolve_source_db(None, None)
            enterprise_db = resolved if Path(str(resolved)).is_file() else None
        except Exception:  # noqa: BLE001 — 缺库如实上报，不编造
            enterprise_db = None
        ent_stats = _sqlite_stats(enterprise_db)
        manifest: dict = {}
        if enterprise_db is not None:
            manifest_path = Path(str(enterprise_db)).parent / "manifest.json"
            if manifest_path.is_file():
                try:
                    import json as _json

                    parsed = _json.loads(manifest_path.read_text(encoding="utf-8"))
                    if isinstance(parsed, dict):
                        manifest = parsed
                except (OSError, ValueError):
                    manifest = {}
        totals = manifest.get("totals") or {}

        index_consistent = None
        try:
            from ..knowledge.pipeline import _app_corpus_dir, build_index_material, index_status
            from .knowledge import _vector_store as resolve_store

            material = build_index_material(
                _app_corpus_dir(request.app), runtime=runtime_config
            )
            status = index_status(
                chunks=material["chunks"],
                vector_store=resolve_store(request),
                runtime=runtime_config,
                fingerprint="",
            )
            index_consistent = bool(status.get("consistent"))
        except Exception:  # noqa: BLE001 — 测不到如实 null
            index_consistent = None

        enterprise = {
            "dataset_id": "enterprise-demo",
            "tables": totals.get("tables", ent_stats["tables"]),
            "rows_imported": totals.get("imported"),
            "rows_quarantined": totals.get("quarantined"),
            "window": ent_stats["window"],
            "sqlite_present": ent_stats["sqlite_present"],
            "index_consistent": index_consistent,
            "generated_at": manifest.get("generated_at"),
            "rows_total_actual": ent_stats["rows_total"],
        }
        return JSONResponse(
            status_code=200,
            content={
                "state": "ok" if (retail_stats["sqlite_present"] or enterprise_db) else "missing",
                "retail": retail,
                "enterprise": enterprise,
            },
        )

    return router
