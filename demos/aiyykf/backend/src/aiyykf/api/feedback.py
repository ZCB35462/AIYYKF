"""Feedback + personal preferences HTTP API (T19).

Auth/CSRF patterns follow api/analysis.py:
- session cookie identity
- X-CSRF-Token compared with secrets.compare_digest on mutating routes
- capability gates; 401 UNAUTHORIZED / 403 ACCESS_DENIED|CSRF_FAILED

Routes (plan 01):
- POST /api/feedback            — bind own result/run + target assertion; no auto-publish
- GET  /api/feedback/mine       — own feedback only
- GET  /api/feedback/{id}       — own or review_feedback scope (not auto-granted)
- POST /api/feedback/{id}/review    — review_feedback capability
- POST /api/feedback/{id}/link-fix  — candidate_hash + validation_ids; still pending
- GET/POST/DELETE /api/preferences  — personal whitelist prefs
"""

from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import APIRouter, Cookie, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..core.audit import AuditLog
from ..core.identity import AccessDenied, AccountStore, authorize
from ..improvement.eval_candidates import (
    CandidateEvalStore,
    CandidateStatus,
    FeedbackKind,
)
from ..improvement.feedback import FeedbackError, FeedbackService, RootCause
from ..improvement.preferences import (
    PreferenceService,
    PreferenceValueTypeError,
    UnknownPreferenceKey,
)

SESSION_COOKIE = "session"


class SubmitFeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result_id: str
    target: str
    comment: str
    expected: str | None = None


class ReviewFeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classification: RootCause
    evidence_refs: list[str] = Field(default_factory=list)


class LinkFixIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_hash: str
    validation_ids: list[str] = Field(default_factory=list)


class KnowledgeFeedbackIn(BaseModel):
    """**知识库问答的三类反馈** —— 各自指向一个优化环节。"""

    model_config = ConfigDict(extra="forbid")

    question: str
    kind: FeedbackKind
    comment: str = ""
    cited_chunk_ids: list[str] = Field(default_factory=list)


class ConfirmCandidateIn(BaseModel):
    """人工确认候选用例 **并标金标**。"""

    model_config = ConfigDict(extra="forbid")

    gold_doc_ids: list[str] = Field(default_factory=list)
    gold_chunks: list[dict] = Field(default_factory=list)
    note: str = ""


class RejectCandidateIn(BaseModel):
    """人工判定「不是真问题」—— **也要留痕**。"""

    model_config = ConfigDict(extra="forbid")

    note: str = ""


class PreferenceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    value: str
    expected_revision: int


class PreferenceDeleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str


def _err(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "trace_id": secrets.token_hex(8),
                "retryable": False,
                "safe_details": {},
            }
        },
    )


def build_feedback_router(
    store: AccountStore,
    audit: AuditLog,
    feedback_service: FeedbackService | None = None,
    preference_service: PreferenceService | None = None,
    candidate_store: CandidateEvalStore | None = None,
    regression_path: Path | str | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["feedback"])
    fb_svc = feedback_service or FeedbackService()
    pref_svc = preference_service or PreferenceService()
    cand_svc = candidate_store or CandidateEvalStore()

    def _regression_file() -> Path:
        """回归评测集文件位置。**转正的动作是写进这个文件。**"""
        if regression_path is not None:
            return Path(regression_path)
        from ..core.assets import eval_root

        return Path(eval_root()) / "rag_regression_cases.jsonl"

    def _identity(session: str | None):
        identity = store.identity_for_session(session)
        if identity is None:
            raise AccessDenied("UNAUTHORIZED", "未登录或会话已失效")
        return identity

    def _require_csrf(sess, x_csrf_token: str | None) -> None:
        if (
            not sess
            or not x_csrf_token
            or not secrets.compare_digest(x_csrf_token, sess.csrf_token)
        ):
            raise AccessDenied("CSRF_FAILED", "CSRF 校验失败")

    # ---- feedback ----------------------------------------------------------

    @router.post("/feedback")
    def submit_feedback(
        payload: SubmitFeedbackIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            _require_csrf(store.get_session(session), x_csrf_token)
            view = fb_svc.submit_feedback(
                identity,
                payload.result_id,
                payload.target,
                payload.comment,
                expected=payload.expected,
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)

        audit.record(
            action="feedback.submit",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"result_id": payload.result_id, "target": payload.target},
        )
        return JSONResponse(status_code=200, content=view.model_dump())

    @router.get("/feedback/mine")
    def list_mine(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            views = fb_svc.list_mine(identity)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        return JSONResponse(
            status_code=200,
            content={"feedback": [v.model_dump() for v in views]},
        )

    @router.get("/feedback/reviews")
    def list_reviews(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        """Reviewer workbench list — requires review_feedback capability."""
        try:
            identity = _identity(session)
            views = fb_svc.list_for_review(identity)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        audit.record(
            action="feedback.list_reviews",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"count": len(views)},
        )
        return JSONResponse(
            status_code=200,
            content={"feedback": [v.model_dump() for v in views]},
        )

    @router.get("/feedback/{feedback_id}")
    def get_feedback(
        feedback_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            view = fb_svc.get_feedback(identity, feedback_id)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except KeyError:
            return _err("NOT_FOUND", "反馈不存在", 404)
        return JSONResponse(status_code=200, content=view.model_dump())

    @router.post("/feedback/{feedback_id}/review")
    def review_feedback(
        feedback_id: str,
        payload: ReviewFeedbackIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            _require_csrf(store.get_session(session), x_csrf_token)
            view = fb_svc.review_feedback(
                identity,
                feedback_id,
                payload.classification,
                payload.evidence_refs,
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except KeyError:
            return _err("NOT_FOUND", "反馈不存在", 404)

        audit.record(
            action="feedback.review",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"feedback_id": feedback_id},
        )
        return JSONResponse(status_code=200, content=view.model_dump())

    @router.post("/feedback/{feedback_id}/link-fix")
    def link_fix(
        feedback_id: str,
        payload: LinkFixIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            _require_csrf(store.get_session(session), x_csrf_token)
            from ..core.identity import authorize

            authorize(identity, "review_feedback")
            view = fb_svc.link_fix(
                feedback_id,
                candidate_hash=payload.candidate_hash,
                validation_ids=payload.validation_ids,
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except KeyError:
            return _err("NOT_FOUND", "反馈不存在", 404)

        audit.record(
            action="feedback.link_fix",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={
                "feedback_id": feedback_id,
                "candidate_hash": payload.candidate_hash[:12],
            },
        )
        return JSONResponse(status_code=200, content=view.model_dump())

    # ---- 知识库反馈 → 候选评测集（T55） -----------------------------------

    @router.post("/knowledge/feedback")
    def submit_knowledge_feedback(
        payload: KnowledgeFeedbackIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """**知识库问答反馈** —— 三类，分别路由到三个优化环节。

        提交后**自动进候选评测集**（带 kind 标签）。

        **注意**：进的是**候选池**，不是回归集 ——
        回归集必须人工确认并标了金标才算数。
        """
        try:
            identity = _identity(session)
            _require_csrf(store.get_session(session), x_csrf_token)
            authorize(identity, "submit_feedback")
            q = (payload.question or "").strip()
            if not q:
                return _err("EMPTY_QUESTION", "问题不能为空", 400)
            # 原反馈也留一份 —— 复核流程不受影响
            fb = fb_svc.submit_feedback(
                identity,
                payload.kind.value,
                f"knowledge:{payload.kind.value}",
                payload.comment or payload.kind.label,
            )
            case = cand_svc.add(
                question=q,
                kind=payload.kind,
                source_feedback_id=fb.feedback_id,
                note=payload.comment,
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        audit.record(
            action="knowledge.feedback.submit",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome=case.status.value,
            safe_details={
                "case_id": case.case_id,
                "kind": payload.kind.value,
                "lane": payload.kind.optimization_lane,
            },
        )
        return JSONResponse(
            status_code=200,
            content={
                "feedback": fb.model_dump(),
                "candidate": case.as_dict(),
                "message": (
                    f"已进候选评测集（{payload.kind.label} → {payload.kind.optimization_lane} 环节）",
                    "人工确认并标金标后才会转正为回归用例"
                ),
            },
        )

    @router.get("/knowledge/feedback/candidates")
    def list_candidates(
        lane: str | None = None,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """**候选评测集列表**（需 review_feedback 能力）。

        `?lane=retrieval` 只看召回环节的待办。
        """
        try:
            identity = _identity(session)
            authorize(identity, "review_feedback")
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        cases = cand_svc.list_all()
        if lane:
            cases = [c for c in cases if c.kind.optimization_lane == lane]
        return JSONResponse(
            status_code=200,
            content={"candidates": [c.as_dict() for c in cases]},
        )

    @router.post("/knowledge/feedback/candidates/{case_id}/confirm")
    def confirm_candidate(
        case_id: str,
        payload: ConfirmCandidateIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """**人工确认 + 标金标**。"""
        try:
            identity = _identity(session)
            _require_csrf(store.get_session(session), x_csrf_token)
            authorize(identity, "review_feedback")
            case = cand_svc.confirm(
                case_id,
                gold_doc_ids=payload.gold_doc_ids,
                gold_chunks=payload.gold_chunks,
                note=payload.note,
                reviewed_by=identity.user_id,
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except KeyError:
            return _err("NOT_FOUND", "候选用例不存在", 404)
        audit.record(
            action="knowledge.candidate.confirm",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="confirmed",
            safe_details={"case_id": case_id, "has_gold": case.has_gold},
        )
        return JSONResponse(status_code=200, content=case.as_dict())

    @router.post("/knowledge/feedback/candidates/{case_id}/reject")
    def reject_candidate(
        case_id: str,
        payload: RejectCandidateIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """**人工判定不是真问题** —— 也留痕。"""
        try:
            identity = _identity(session)
            _require_csrf(store.get_session(session), x_csrf_token)
            authorize(identity, "review_feedback")
            case = cand_svc.reject(
                case_id, note=payload.note, reviewed_by=identity.user_id
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except KeyError:
            return _err("NOT_FOUND", "候选用例不存在", 404)
        return JSONResponse(status_code=200, content=case.as_dict())

    @router.post("/knowledge/feedback/candidates/{case_id}/promote")
    def promote_candidate(
        case_id: str,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        """**一键转正** —— 写进回归评测集文件。

        **门槛**：已确认 **且** 有金标。
        没金标的用例算出来的分是假的，不许进回归集。
        """
        try:
            identity = _identity(session)
            _require_csrf(store.get_session(session), x_csrf_token)
            authorize(identity, "review_feedback")
            result = cand_svc.promote(case_id, regression_path=_regression_file())
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except KeyError:
            return _err("NOT_FOUND", "候选用例不存在", 404)
        if not result.promoted:
            return _err("PROMOTION_REJECTED", result.reason, 409,
                        case_id=result.case_id)
        audit.record(
            action="knowledge.candidate.promote",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="promoted",
            safe_details={"case_id": result.case_id},
        )
        return JSONResponse(status_code=200, content=result.as_dict())

    # ---- preferences -------------------------------------------------------

    @router.get("/preferences")
    def list_preferences(
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        prefs = pref_svc.list_mine(identity)
        return JSONResponse(
            status_code=200,
            content={
                "preferences": prefs,
                "revision": pref_svc.current_revision(identity),
            },
        )

    @router.post("/preferences")
    def set_preference(
        payload: PreferenceIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            _require_csrf(store.get_session(session), x_csrf_token)
            view = pref_svc.set_preference(
                identity,
                payload.key,
                payload.value,
                expected_revision=payload.expected_revision,
            )
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except UnknownPreferenceKey as exc:
            return _err("UNKNOWN_PREFERENCE_KEY", str(exc), 400)
        except PreferenceValueTypeError as exc:
            return _err("PREFERENCE_VALUE_INVALID", str(exc), 400)
        except ValueError as exc:
            return _err("REVISION_MISMATCH", str(exc), 409)

        audit.record(
            action="preferences.set",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"key": payload.key},
        )
        return JSONResponse(status_code=200, content=view.model_dump())

    @router.delete("/preferences")
    def delete_preference(
        payload: PreferenceDeleteIn,
        session: str | None = Cookie(default=None, alias=SESSION_COOKIE),
        x_csrf_token: str | None = Header(default=None),
    ) -> JSONResponse:
        try:
            identity = _identity(session)
            _require_csrf(store.get_session(session), x_csrf_token)
            pref_svc.delete_preference(identity, payload.key)
        except AccessDenied as exc:
            status = 401 if exc.code == "UNAUTHORIZED" else 403
            return _err(exc.code, exc.message, status)
        except UnknownPreferenceKey as exc:
            return _err("UNKNOWN_PREFERENCE_KEY", str(exc), 400)

        audit.record(
            action="preferences.delete",
            user_id=identity.user_id,
            trace_id=secrets.token_hex(8),
            outcome="success",
            safe_details={"key": payload.key},
        )
        return JSONResponse(
            status_code=200,
            content={"ok": True, "revision": pref_svc.current_revision(identity)},
        )

    return router
