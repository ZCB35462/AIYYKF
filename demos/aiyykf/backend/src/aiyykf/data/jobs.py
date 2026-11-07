"""Single-process generation jobs: state machine + cancel intent (T03)."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

JobState = Literal[
    "accepted",
    "starting",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    "interrupted",
]


@dataclass
class Job:
    job_id: str
    request_id: str
    state: JobState
    phase: str = "queued"
    completed_units: int = 0
    total_units: int | None = None
    cancel_requested: bool = False
    candidate_id: str | None = None
    revision: int = 1
    safe_error: str | None = None
    owner_token: str = field(default_factory=lambda: secrets.token_urlsafe(16))

    def view(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "request_id": self.request_id,
            "state": self.state,
            "phase": self.phase,
            "completed_units": self.completed_units,
            "total_units_or_null": self.total_units,
            "cancel_requested": self.cancel_requested,
            "candidate_id": self.candidate_id,
            "revision": self.revision,
            "safe_error": self.safe_error,
        }


class JobStore:
    """One active job at a time; request_id idempotent (T03)."""

    def __init__(self) -> None:
        self._by_id: dict[str, Job] = {}
        self._by_request: dict[str, str] = {}
        self._active_id: str | None = None

    def submit(self, request_id: str) -> tuple[Job, bool]:
        """Return (job, created). Same request_id returns original job."""
        if request_id in self._by_request:
            return self._by_id[self._by_request[request_id]], False
        if self._active_id is not None:
            active = self._by_id[self._active_id]
            if active.state in ("accepted", "starting", "running"):
                raise BusyError(active.job_id)
        job = Job(job_id=str(uuid.uuid4()), request_id=request_id, state="accepted")
        self._by_id[job.job_id] = job
        self._by_request[request_id] = job.job_id
        self._active_id = job.job_id
        return job, True

    def get(self, job_id: str) -> Job | None:
        return self._by_id.get(job_id)

    def request_cancel(self, job_id: str) -> Job:
        job = self._by_id[job_id]
        if job.state in ("accepted", "starting", "running"):
            job.cancel_requested = True  # intent, not terminal
            job.revision += 1
        return job

    def finish(self, job_id: str, *, state: JobState, error: str | None = None) -> Job:
        job = self._by_id[job_id]
        if job.cancel_requested and state == "succeeded":
            # cancel intent first: refuse late success
            job.state = "cancelled"
            job.revision += 1
            return job
        job.state = state
        job.safe_error = error
        job.revision += 1
        if self._active_id == job_id and state in (
            "succeeded",
            "failed",
            "cancelled",
            "interrupted",
        ):
            self._active_id = None
        return job


class BusyError(Exception):
    def __init__(self, active_job_id: str) -> None:
        self.active_job_id = active_job_id
        super().__init__("another job is active")
