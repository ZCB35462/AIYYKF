"""Admin evaluations API（计划 T16/T17 交界）：运行验证 → 证据 → 激活门禁。

- POST /run：suite（dev/holdout/rag）× profile（real/stub/not_run）在后台线程
  执行 run_eval；完成后报告写 reports/eval/（重启可重放），并登记进
  EvaluationStore（register_suite + record_report + validate 真门禁）。
  stub 全 skip 是诚实结果：门禁判 fail（no_case_executed），绝不放行激活。
- GET /runs/{job_id}：运行记录 + 报告摘要 + 验证结论。
- GET /validations/{candidate_hash}：该候选的全部验证记录（激活门禁依据）。

执行器复用 datasets 的单任务 JobStore（独立实例，一次一个评测任务）。
"""

from __future__ import annotations

import secrets
import threading
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Cookie, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..core.audit import AuditLog
from ..core.identity import AccessDenied, AccountStore, authorize
from ..core.runtime_config import RuntimeConfigStore
from ..data.jobs import BusyError, Job, JobStore
from ..improvement.eval_suites import (
    SUITE_FILES,
    HoldoutRunConfig,
    run_eval,
)
from ..improvement.evaluation import EvaluationStore

SESSION_COOKIE = "session"


class CreateEvalRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    suite: str
    profile: str = "real"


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


class EvalRunRegistry:
    """job_id → 运行记录（job 状态 + 报告摘要 + 验证结论）。"""

    def __init__(self) -> None:
        self._runs: dict[str, dict[str, Any]] = {}

    def put(self, record: dict[str, Any]) -> None:
        self._runs[record["job"].job_id] = record

    def get(self, job_id: str) -> dict[str, Any] | None:
        return self._runs.get(job_id)


def _view(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": record["job"].job_id,
        "request_id": record["job"].request_id,
        "state": record["job"].state,
        "phase": record["job"].phase,
        "cancel_requested": record["job"].cancel_requested,
        "revision": record["job"].revision,
        "safe_error": record["job"].safe_error,
        "suite": record["suite"],
        "profile": record["profile"],
        "candidate_hash": record.get("candidate_hash"),
        "validation": record.get("validation"),
        "report": record.get("report"),
    }


def build_admin_evaluations_router(
    store: AccountStore,
    audit: AuditLog,
    eval_store: EvaluationStore,
    runtime_config: RuntimeConfigStore,
    root: Path,
    resolve_dataset: Callable[[], tuple[Path, str]],
) -> APIRouter:
    router = APIRouter(prefix="/api/admin/evaluations", tags=["admin-evaluations"])
    job_store = JobStore()
    registry = EvalRunRegistry()

    def _authorized(session: str | None, x_csrf_token: str | None):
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

    def _run_job(job: Job, suite: str, profile: str) -> None:
        try:
            job.state = "running"
            job.phase = "cases"
            job.total_units = None
            job.revision += 1
            db_path, dataset_id = resolve_dataset()
            report = run_eval(
                HoldoutRunConfig(
                    profile=profile,
                    output_name=f"{suite}-run-{job.request_id}.json",
                ),
                suite_name=suite,
                root=root,
                database_path=db_path,
                dataset_id=dataset_id,
            )
            report.pop("_output_path", None)
            cand = str(report.get("candidate_hash") or "")
            record = registry.get(job.job_id)
            assert record is not None
            record["candidate_hash"] = cand
            record["report"] = {
                k: report[k]
                for k in (
                    "suite_id",
                    "suite_hash",
                    "candidate_hash",
                    "profile",
                    "model",
                    "n_total",
                    "n_pass",
                    "n_fail",
                    "n_refused",
                    "n_skip",
                    "n_error",
                    "n_run",
                    "score",
                    "results",
                )
            }
            if job.cancel_requested:
                job_store.finish(job.job_id, state="cancelled")
                return
            # 证据入库 + 真门禁判定（无 case 执行 → fail，不放行激活）
            eval_store.register_suite(
                str(report["suite_id"]), str(report["suite_hash"])
            )
            from ..improvement.evaluation_runner import CaseOutcome, EvalReport

            eval_store.record_report(
                EvalReport(
                    candidate_hash=cand,
                    suite_id=str(report["suite_id"]),
                    suite_hash=str(report["suite_hash"]),
                    results=tuple(
                        CaseOutcome(
                            case_id=str(item["case_id"]),
                            status=str(item["status"]),
                            detail=item.get("detail"),
                        )
                        for item in report.get("results", [])
                    ),
                    n_total=int(report["n_total"]),
                    n_pass=int(report["n_pass"]),
                    n_fail=int(report["n_fail"]),
                    n_refused=int(report["n_refused"]),
                    n_skip=int(report["n_skip"]),
                    n_error=int(report["n_error"]),
                    n_run=int(report["n_run"]),
                    score=float(report["score"]),
                )
            )
            view = eval_store.validate(cand, str(report["suite_id"]))
            record["validation"] = view.model_dump()
            job.candidate_id = cand
            job_store.finish(job.job_id, state="succeeded")
        except Exception as exc:  # noqa: BLE001 — 失败必须落到显式终态
            job_store.finish(job.job_id, state="failed", error=str(exc)[:200])

    @router.post("/run", status_code=202)
    def create_run(
        payload: CreateEvalRunIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _authorized(session, x_csrf_token)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        if payload.suite not in SUITE_FILES:
            return _err(
                "UNKNOWN_SUITE",
                f"未知题集：{payload.suite}",
                400,
                known=sorted(SUITE_FILES),
            )
        if payload.profile not in ("real", "stub", "not_run"):
            return _err("UNKNOWN_PROFILE", "profile 仅支持 real/stub/not_run", 400)
        try:
            job, created = job_store.submit(payload.request_id)
        except BusyError as exc:
            return _err(
                "BUSY", "已有评测任务在运行", 409, active_job_id=exc.active_job_id
            )
        if created:
            registry.put(
                {
                    "job": job,
                    "suite": payload.suite,
                    "profile": payload.profile,
                    "candidate_hash": None,
                    "validation": None,
                    "report": None,
                }
            )
            thread = threading.Thread(
                target=_run_job,
                args=(job, payload.suite, payload.profile),
                daemon=True,
            )
            thread.start()
        audit.record(
            action="evaluations.run.create",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="accepted" if created else "idempotent",
            safe_details={"suite": payload.suite, "profile": payload.profile},
        )
        record = registry.get(job.job_id)
        return JSONResponse(
            status_code=202, content=_view(record) if record else job.view()
        )

    @router.get("/runs/{job_id}")
    def get_run(
        job_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = store.identity_for_session(session)
            if identity is None:
                raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        except AccessDenied as exc:
            return _err(exc.code, exc.message, 401)
        record = registry.get(job_id)
        if record is None:
            return _err("NOT_FOUND", "评测任务不存在", 404)
        return JSONResponse(status_code=200, content=_view(record))

    @router.get("/validations/{candidate_hash}")
    def list_validations(
        candidate_hash: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = store.identity_for_session(session)
            if identity is None:
                raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
            authorize(identity, "publish_config")
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        views = eval_store.list_validations(candidate_hash)
        return JSONResponse(
            status_code=200,
            content={"validations": [v.model_dump() for v in views]},
        )

    return router
