"""Config release: compile → validate → activate/rollback (T13)."""

from __future__ import annotations

import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .identity import Identity, authorize
from ..improvement.evaluation import EvaluationStore


class ReleaseBlocked(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class ReleaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_id: str
    candidate_hash: str
    revision: int
    state: Literal["active", "rolled_back", "superseded"]
    created_by: str
    created_at: float
    previous_release_id: str | None = None


class ReleaseView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_id: str
    candidate_hash: str
    revision: int
    state: str
    created_by: str
    created_at: float
    previous_release_id: str | None = None


class ReleaseService:
    """In-memory release lifecycle. Feedback/preferences survive rollback."""

    def __init__(self, evaluation_store: EvaluationStore | None = None) -> None:
        self._eval = evaluation_store or EvaluationStore()
        self._releases: list[ReleaseManifest] = []
        self._revision = 0
        self._active_release_id: str | None = None
        self._feedback: dict[str, Any] = {}
        self._preferences: dict[str, Any] = {}

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def feedback(self) -> dict[str, Any]:
        return self._feedback

    @property
    def preferences(self) -> dict[str, Any]:
        return self._preferences

    def activate(
        self,
        candidate_hash: str,
        expected_base_revision: int,
        identity: Identity,
    ) -> ReleaseView:
        authorize(identity, "publish_config")

        if expected_base_revision != self._revision:
            raise ReleaseBlocked(
                "REVISION_MISMATCH",
                f"expected revision {expected_base_revision}, current {self._revision}",
            )

        if not self._eval.has_passing(candidate_hash):
            raise ReleaseBlocked(
                "JOB_NOT_SUCCEEDED",
                f"candidate {candidate_hash[:12]} has no successful validation job",
            )

        # supersede previous active
        if self._active_release_id:
            for i, r in enumerate(self._releases):
                if r.release_id == self._active_release_id and r.state == "active":
                    self._releases[i] = r.model_copy(update={"state": "superseded"})

        self._revision += 1
        release = ReleaseManifest(
            release_id=str(uuid.uuid4()),
            candidate_hash=candidate_hash,
            revision=self._revision,
            state="active",
            created_by=identity.user_id,
            created_at=time.time(),
            previous_release_id=self._active_release_id,
        )
        self._releases.append(release)
        self._active_release_id = release.release_id
        return _to_view(release)

    def rollback(
        self,
        release_id: str,
        expected_base_revision: int,
        identity: Identity,
    ) -> ReleaseView:
        """Undo the currently active release_id and restore its predecessor."""
        authorize(identity, "publish_config")

        if expected_base_revision != self._revision:
            raise ReleaseBlocked(
                "REVISION_MISMATCH",
                f"expected revision {expected_base_revision}, current {self._revision}",
            )

        if release_id != self._active_release_id:
            raise ReleaseBlocked(
                "NOT_ACTIVE",
                f"release {release_id} is not the currently active release",
            )

        # find the release being undone
        target: ReleaseManifest | None = None
        for r in self._releases:
            if r.release_id == release_id:
                target = r
                break
        if target is None:
            raise ReleaseBlocked("NOT_FOUND", f"release {release_id} not found")

        # restore predecessor's candidate_hash
        prev_hash = target.previous_release_id
        if prev_hash is None:
            raise ReleaseBlocked("NOT_FOUND", "no previous release to roll back to")
        prev: ReleaseManifest | None = None
        for r in self._releases:
            if r.release_id == prev_hash:
                prev = r
                break
        if prev is None:
            raise ReleaseBlocked("NOT_FOUND", "previous release not found")

        # mark current active as rolled_back
        if self._active_release_id:
            for i, r in enumerate(self._releases):
                if r.release_id == self._active_release_id and r.state == "active":
                    self._releases[i] = r.model_copy(update={"state": "rolled_back"})

        # rollback does NOT delete feedback/preferences
        # (explicitly preserved — they live in self._feedback / self._preferences)

        self._revision += 1
        restored = ReleaseManifest(
            release_id=str(uuid.uuid4()),
            candidate_hash=prev.candidate_hash,
            revision=self._revision,
            state="active",
            created_by=identity.user_id,
            created_at=time.time(),
            previous_release_id=self._active_release_id,
        )
        self._releases.append(restored)
        self._active_release_id = restored.release_id
        return _to_view(restored)

    def list_releases(self) -> list[ReleaseView]:
        return [_to_view(r) for r in reversed(self._releases)]


def _to_view(m: ReleaseManifest) -> ReleaseView:
    return ReleaseView(**m.model_dump())
