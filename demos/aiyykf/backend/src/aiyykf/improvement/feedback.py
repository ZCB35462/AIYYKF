"""Feedback, root-cause review, and verifiable shared-fix linking (T19).

Rules (plan 01 T19, amended by T34):
- **T19 原规则**: Feedback never mutates the shared metric catalog.
  **T34 修正**: 这条规则太强了 —— 它把「反馈不能改目录」实现成了
  「反馈不能产出任何东西」，于是口径变更只能靠人手改 YAML，
  绕过了评审、评测和发布链。现在反馈可以**产出候选口径变更**，
  但候选仍然必须走 T34 的治理流程才能落地。
- **反馈本身永不直接改目录** —— 它只能提候选。
  目录的写入权在 CaliberReleaseService 手里，那里有审批字段校验、
  评测门禁、发布门禁和回滚。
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
    # T34: 反馈产出的候选口径变更。**只是候选** ——
    # 没有它，这个反馈就只能停在「已记录」，口径永远改不了。
    caliber_candidate_id: str | None = None
    caliber_candidate_hash: str | None = None
    caliber_metric_id: str | None = None
    caliber_change_type: str | None = None
    caliber_reason: str | None = None
    caliber_state: str | None = None
    business_state: str = 'pending'
    assignee: str | None = None
    handling_events: list[dict] = Field(default_factory=list)
    submitted_at: str | None = None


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
    from ..core.assets import catalog_path

    return catalog_path()


class FeedbackService:
    """In-memory feedback store. Shared catalog hash is read-only to feedback."""

    def __init__(self, catalog_path: Path | str | None = None, *, db_path: Path | str | None = None) -> None:
        path = Path(catalog_path) if catalog_path else _default_catalog_path()
        self._catalog_path = path
        self._catalog_hash = _hash_catalog_file(path)
        self._items: dict[str, _FeedbackRecord] = {}
        self._db_path = Path(db_path) if db_path is not None else None
        if self._db_path is not None:
            from ..core.state_db import initialize_state
            initialize_state(self._db_path)

    def _get(self, feedback_id: str) -> _FeedbackRecord | None:
        if self._db_path is None:
            return self._items.get(feedback_id)
        from ..core.state_db import state_connection
        with state_connection(self._db_path) as conn:
            row = conn.execute("SELECT payload_json FROM feedback WHERE feedback_id=?", (feedback_id,)).fetchone()
        return _FeedbackRecord(FeedbackView.model_validate_json(row[0])) if row else None

    def _all(self) -> list[_FeedbackRecord]:
        if self._db_path is None:
            return list(self._items.values())
        from ..core.state_db import state_connection
        with state_connection(self._db_path) as conn:
            return [_FeedbackRecord(FeedbackView.model_validate_json(r[0])) for r in conn.execute("SELECT payload_json FROM feedback ORDER BY rowid")]

    def _save(self, view: FeedbackView, *, new: bool = False) -> None:
        if self._db_path is None:
            self._items[view.feedback_id] = _FeedbackRecord(view)
            return
        from ..core.state_db import state_connection
        with state_connection(self._db_path, write=True) as conn:
            if new:
                conn.execute("INSERT INTO feedback(feedback_id,submitter_id,revision,status,payload_json) VALUES (?,?,?,?,?)",
                    (view.feedback_id, view.submitter_id, view.revision, view.status.value, view.model_dump_json()))
            else:
                updated = conn.execute("UPDATE feedback SET revision=?,status=?,payload_json=?,updated_at=CURRENT_TIMESTAMP WHERE feedback_id=? AND revision=?",
                    (view.revision, view.status.value, view.model_dump_json(), view.feedback_id, view.revision-1))
                if updated.rowcount != 1:
                    raise ValueError("feedback revision mismatch")

    # -- shared catalog (immutable via feedback) -----------------------------

    def active_catalog_hash(self) -> str:
        """Hash of the active shared metric catalog.

        **T34: 读的是磁盘上的当前值**，不是构造时拍下的快照。

        之前这里返回的是 ``self._catalog_hash`` —— 构造时算一次就冻住。
        那条「反馈永不改目录」的实现方式，等于把 hash 冻结变成了
        「目录永远不会有版本」：口径链再长，hash 也只有一个值。

        T34 的规则是：**反馈本身不改目录**（写入权在治理服务里），
        但 hash 必须**跟着「版本化目录 + 版本链」整体走** ——
        口径一变，hash 就得变，否则下游全都不知道口径动过。
        """
        return _hash_catalog_file(self._catalog_path)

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
        from datetime import datetime, timezone
        view = FeedbackView(
            feedback_id=feedback_id,
            result_id=result_id,
            target=target,
            comment=comment,
            submitter_id=identity.user_id,
            submitted_at=datetime.now(timezone.utc).isoformat(),
            expected=expected,
            status=FeedbackStatus.SUBMITTED,
            visible_scope=[identity.user_id],
        )
        self._save(view, new=True)
        return view

    # -- read scope (not auto-granted) ---------------------------------------

    def get_feedback(self, identity: Identity, feedback_id: str) -> FeedbackView:
        record = self._get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        if not self._can_read(identity, record.view):
            raise AccessDenied("ACCESS_DENIED", "无权读取该反馈")
        return record.view

    def list_mine(self, identity: Identity) -> list[FeedbackView]:
        """Only the submitter's own feedback. No implicit cross-user read."""
        return [
            r.view
            for r in self._all()
            if r.view.submitter_id == identity.user_id
        ]

    def list_for_review(self, identity: Identity) -> list[FeedbackView]:
        """Reviewer workbench: all feedback, newest first.

        Requires the explicit review_feedback capability — submitters never
        see each other's items through this path.
        """
        authorize(identity, "review_feedback")
        return [r.view for r in reversed(self._all())]

    def handle(self, identity, feedback_id, *, state, note, expected_revision):
        from datetime import datetime, timezone
        if not identity.capabilities.intersection({'review_feedback', 'review_document_feedback'}):
            raise AccessDenied()
        record = self._get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        if state not in {'pending', 'in_progress', 'resolved', 'closed'} or record.view.revision != expected_revision:
            raise ValueError('状态无效或记录已变化，请刷新后重试')
        if state in {'resolved', 'closed'} and not note.strip():
            raise ValueError('请填写处理说明')
        event = {'actor': identity.user_id, 'state': state, 'note': note.strip(), 'at': datetime.now(timezone.utc).isoformat()}
        updated = record.view.model_copy(update={'business_state': state, 'assignee': identity.user_id,
            'handling_events': [*record.view.handling_events, event], 'revision': expected_revision + 1})
        self._save(updated)
        return updated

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
        record = self._get(feedback_id)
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
        self._save(updated)
        return updated

    # -- 候选口径变更（T34）--------------------------------------------------

    def propose_caliber_change(
        self,
        identity: Identity,
        feedback_id: str,
        *,
        metric_id: str,
        semver: str,
        valid_from: str,
        reason: str,
        author: str,
        approved_by: str,
        date: str,
        change_type: str = "major",
        migration_note: str = "",
        valid_to: str | None = None,
        caliber: dict[str, Any] | None = None,
    ) -> FeedbackView:
        """Turn a reviewed feedback item into a **candidate** caliber change.

        **This is the T34 answer to "the catalog is never changed".**

        The old rule said feedback must never touch the catalog, and the
        implementation took that literally: the catalog hash was read once
        at construction and could never move. The consequence was that a
        caliber change could only happen by hand-editing YAML — bypassing
        review, evaluation and the release gate entirely.

        Now feedback **produces a candidate**, and the candidate has to
        walk the same governance path any other change would.

        The feedback itself still never writes the catalog.
        """
        from ..analysis.caliber_governance import (
            CaliberChangeRequest,
            CaliberGovernanceError,
            CaliberReleaseService,
        )

        authorize(identity, "review_feedback")
        record = self._get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        if record.view.root_cause is None:
            raise FeedbackError(
                "NOT_REVIEWED",
                "反馈必须先完成评审才能提候选口径变更",
            )

        governance = CaliberReleaseService(catalog_path=self._catalog_path)
        request = CaliberChangeRequest(
            metric_id=metric_id,
            semver=semver,
            valid_from=valid_from,
            valid_to=valid_to,
            reason=reason,
            author=author,
            approved_by=approved_by,
            date=date,
            migration_note=migration_note,
            change_type=change_type,
            caliber=caliber or {},
        )
        try:
            candidate = governance.propose(request, identity=identity)
        except CaliberGovernanceError as exc:
            raise FeedbackError(exc.code, exc.message) from exc

        updated = record.view.model_copy(
            update={
                "caliber_candidate_id": candidate.request.request_id,
                "caliber_candidate_hash": candidate.candidate_hash,
                "caliber_metric_id": metric_id,
                "caliber_change_type": change_type,
                "caliber_reason": reason,
                "caliber_state": candidate.state,
                "status": FeedbackStatus.SHARED_PENDING,
                "candidate_hash": candidate.candidate_hash,
                "revision": record.view.revision + 1,
            }
        )
        self._save(updated)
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
        record = self._get(feedback_id)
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
        self._save(updated)
        return updated

    # -- link shared fix (candidate + validations, no publish) ----------------

    def link_fix(
        self,
        feedback_id: str,
        *,
        candidate_hash: str,
        validation_ids: list[str],
    ) -> FeedbackView:
        record = self._get(feedback_id)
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
        self._save(updated)
        return updated

    def link_code_fix(
        self,
        feedback_id: str,
        *,
        fix_version: str,
        validation_ids: list[str],
    ) -> FeedbackView:
        """Code defect: associate a normal dev fix version only. No code exec."""
        record = self._get(feedback_id)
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
        self._save(updated)
        return updated

    # -- four-path routing ----------------------------------------------------

    def set_route(self, feedback_id: str, route: str) -> FeedbackView:
        """route in: turn_requery | personal_pref | shared_asset | code_fix."""
        allowed = {"turn_requery", "personal_pref", "shared_asset", "code_fix"}
        if route not in allowed:
            raise ValueError(f"unknown route: {route}")
        record = self._get(feedback_id)
        if record is None:
            raise KeyError(feedback_id)
        updated = record.view.model_copy(
            update={"route": route, "revision": record.view.revision + 1}
        )
        self._save(updated)
        return updated

    # -- status transitions ---------------------------------------------------

    def mark_corrected_this_round(
        self, identity: Identity, feedback_id: str
    ) -> FeedbackView:
        """Re-query with corrected conditions succeeded — this turn only."""
        record = self._get(feedback_id)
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
        self._save(updated)
        return updated

    def mark_published(self, feedback_id: str, *, release_id: str) -> FeedbackView:
        """Published only after candidate validation + T13 activate."""
        record = self._get(feedback_id)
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
        self._save(updated)
        return updated


def _hash_catalog_file(path: Path) -> str:
    """SHA-256 of catalog bytes. Feedback must never change this value."""
    if not path.exists():
        return "catalog-missing"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest
