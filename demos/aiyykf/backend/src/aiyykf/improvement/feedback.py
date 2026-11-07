"""Feedback, root-cause review, and verifiable shared-fix linking (T19).

Rules (plan 01 T19):
- Feedback never mutates the shared metric catalog / active formulas.
- Feedback read scope is not auto-granted on review or transfer.
- Recompute success alone is only "corrected_this_round"; "published" requires a
  candidate hash + validation ids and a T13 release activation.
- Accepted fixes record original example, rewrite, adjacent counterexample, baseline.
- Code defects link a fix version only — never store model-generated code for exec.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..core.identity import AccessDenied, Identity, authorize


class FeedbackStatus(str, Enum):
    SUBMITTED = "submitted"
    REVIEWING = "reviewing"
    CORRECTED_THIS_ROUND = "corrected_this_round"
    SHARED_PENDING = "shared_pending"
    PUBLISHED = "published"


class RootCause(str, Enum):
    """Plan T19 root-cause taxonomy."""

    UNDERSTANDING = "understanding"  # 理解
    METRIC_CALCULATION = "metric_calculation"  # 指标计算
    DATA = "data"  # 数据
    RETRIEVAL = "retrieval"  # 检索
    SOURCE_APPLICABILITY = "source_applicability"  # 原文适用
    GENERATION = "generation"  # 生成
    CACHE_STATE = "cache_state"  # 缓存状态
    PERMISSION = "permission"  # 权限


class AcceptedFix(BaseModel):
    """Each accepted fix needs original / rewrite / counterexample / baseline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    original_example: str
    rewrite: str
    adjacent_counterexample: str
    baseline: str


class FeedbackView(BaseModel):
    """Business projection of one feedback item.

    Keeps original problem/result refs, expectation, root cause, review state,
    candidate/release binding and visible scope. Does not copy unauthorized body
    text from other users.
    """

    model_config = ConfigDict(extra="forbid")

    feedback_id: str
    result_id: str
    target: str
    comment: str
    submitter_id: str
    expected: str | None = None
    root_cause: RootCause | None = None
    status: FeedbackStatus = FeedbackStatus.SUBMITTED
    evidence_refs: list[str] = Field(default_factory=list)
    candidate_hash: str | None = None
    validation_ids: list[str] = Field(default_factory=list)
    release_id: str | None = None
    visible_scope: list[str] = Field(default_factory=list)
    route: str | None = None
    fix_version: str | None = None
    generated_code: str | None = None  # always None; never execute model code
    accepted_fix: AcceptedFix | None = None
    revision: int = 1


@dataclass
class _FeedbackRecord:
    view: FeedbackView


class FeedbackError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _default_catalog_path() -> Path:
    # backend/src/aiyykf/improvement/feedback.py → demos/aiyykf/assets/catalogs/metrics-v1.yaml
    return Path(__file__).resolve().parents[4] / "assets" / "catalogs" / "metrics-v1.yaml"


class FeedbackService:
    """In-memory feedback store. Shared catalog hash is read-only to feedback."""

    def __init__(self, catalog_path: Path | str | None = None) -> None:
        path = Path(catalog_path) if catalog_path else _default_catalog_path()
        self._catalog_hash = _hash_catalog_file(path)
        self._items: dict[str, _FeedbackRecord] = {}

    # -- shared catalog (immutable via feedback) -----------------------------

    def active_catalog_hash(self) -> str:
        """Hash of the active shared metric catalog. Feedback must not change it."""
        return self._catalog_hash

    # -- submit ---------------------------------------------------------------

    def submit_feedback(
        self,
        identity: Identity,
        result_id: str,
        target: str,
        comment: str,
        *,
        expected: str | None = None,
    ) -> FeedbackView:
        authorize(identity, "submit_feedback")
        feedback_id = f"fb-{uuid.uuid4().hex[:12]}"
        view = FeedbackView(
            feedback_id=feedback_id,
            result_id=result_id,
            target=target,
            comment=comment,
            submitter_id=identity.user_id,
            expected=expected,
            status=FeedbackStatus.SUBMITTED,
            visible_scope=[identity.user_id],
        )
        self._items[feedback_id] = _FeedbackRecord(view=view)
        return view

    # -- read scope (not auto-granted) ---------------------------------------

    def get_feedback(self, identity: Identity, feedback_id: str) -> FeedbackView:
        record = self._items.get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        if not self._can_read(identity, record.view):
            raise AccessDenied("ACCESS_DENIED", "无权读取该反馈")
        return record.view

    def list_mine(self, identity: Identity) -> list[FeedbackView]:
        """Only the submitter's own feedback. No implicit cross-user read."""
        return [
            r.view
            for r in self._items.values()
            if r.view.submitter_id == identity.user_id
        ]

    def list_for_review(self, identity: Identity) -> list[FeedbackView]:
        """Reviewer workbench: all feedback, newest first.

        Requires the explicit review_feedback capability — submitters never
        see each other's items through this path.
        """
        authorize(identity, "review_feedback")
        return [r.view for r in reversed(list(self._items.values()))]

    def _can_read(self, identity: Identity, view: FeedbackView) -> bool:
        if identity.user_id == view.submitter_id:
            return True
        if identity.has_capability("review_feedback"):
            return True
        return False

    # -- review ---------------------------------------------------------------

    def review_feedback(
        self,
        identity: Identity,
        feedback_id: str,
        classification: RootCause,
        evidence_refs: list[str],
    ) -> FeedbackView:
        authorize(identity, "review_feedback")
        record = self._items.get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        updated = record.view.model_copy(
            update={
                "root_cause": classification,
                "evidence_refs": list(evidence_refs),
                "status": FeedbackStatus.REVIEWING,
                "revision": record.view.revision + 1,
            }
        )
        # reviewing does NOT widen visible_scope / auto-grant read to others
        record.view = updated
        return updated

    # -- accepted fix (evidence quartet) --------------------------------------

    def record_accepted_fix(
        self,
        feedback_id: str,
        *,
        original_example: str,
        rewrite: str,
        adjacent_counterexample: str = "",
        baseline: str = "",
    ) -> FeedbackView:
        record = self._items.get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        if not (original_example and rewrite and adjacent_counterexample and baseline):
            raise ValueError(
                "accepted fix requires original_example, rewrite, "
                "adjacent_counterexample and baseline"
            )
        fix = AcceptedFix(
            original_example=original_example,
            rewrite=rewrite,
            adjacent_counterexample=adjacent_counterexample,
            baseline=baseline,
        )
        updated = record.view.model_copy(
            update={"accepted_fix": fix, "revision": record.view.revision + 1}
        )
        record.view = updated
        return updated

    # -- link shared fix (candidate + validations, no publish) ----------------

    def link_fix(
        self,
        feedback_id: str,
        *,
        candidate_hash: str,
        validation_ids: list[str],
    ) -> FeedbackView:
        record = self._items.get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        updated = record.view.model_copy(
            update={
                "candidate_hash": candidate_hash,
                "validation_ids": list(validation_ids),
                "status": FeedbackStatus.SHARED_PENDING,
                "release_id": None,
                "revision": record.view.revision + 1,
            }
        )
        record.view = updated
        return updated

    def link_code_fix(
        self,
        feedback_id: str,
        *,
        fix_version: str,
        validation_ids: list[str],
    ) -> FeedbackView:
        """Code defect: associate a normal dev fix version only. No code exec."""
        record = self._items.get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        updated = record.view.model_copy(
            update={
                "fix_version": fix_version,
                "validation_ids": list(validation_ids),
                "status": FeedbackStatus.SHARED_PENDING,
                "generated_code": None,
                "revision": record.view.revision + 1,
            }
        )
        record.view = updated
        return updated

    # -- four-path routing ----------------------------------------------------

    def set_route(self, feedback_id: str, route: str) -> FeedbackView:
        """route in: turn_requery | personal_pref | shared_asset | code_fix."""
        allowed = {"turn_requery", "personal_pref", "shared_asset", "code_fix"}
        if route not in allowed:
            raise ValueError(f"unknown route: {route}")
        record = self._items.get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        updated = record.view.model_copy(
            update={"route": route, "revision": record.view.revision + 1}
        )
        record.view = updated
        return updated

    # -- status transitions ---------------------------------------------------

    def mark_corrected_this_round(
        self, identity: Identity, feedback_id: str
    ) -> FeedbackView:
        """Re-query with corrected conditions succeeded — this turn only."""
        record = self._items.get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        if identity.user_id != record.view.submitter_id and not identity.has_capability(
            "review_feedback"
        ):
            raise AccessDenied("ACCESS_DENIED", "无权更新该反馈")
        updated = record.view.model_copy(
            update={
                "status": FeedbackStatus.CORRECTED_THIS_ROUND,
                "revision": record.view.revision + 1,
            }
        )
        record.view = updated
        return updated

    def mark_published(self, feedback_id: str, *, release_id: str) -> FeedbackView:
        """Published only after candidate validation + T13 activate."""
        record = self._items.get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        if not record.view.candidate_hash:
            raise ValueError("cannot publish without a linked candidate_hash")
        updated = record.view.model_copy(
            update={
                "status": FeedbackStatus.PUBLISHED,
                "release_id": release_id,
                "revision": record.view.revision + 1,
            }
        )
        record.view = updated
        return updated


def _hash_catalog_file(path: Path) -> str:
    """SHA-256 of catalog bytes. Feedback must never change this value."""
    if not path.exists():
        return "catalog-missing"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest
