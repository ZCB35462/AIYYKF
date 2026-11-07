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

from fastapi import APIRouter, Cookie, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..core.audit import AuditLog
from ..core.identity import AccessDenied, AccountStore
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
) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["feedback"])
    fb_svc = feedback_service or FeedbackService()
    pref_svc = preference_service or PreferenceService()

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
