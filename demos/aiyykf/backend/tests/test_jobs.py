"""T03 job state machine: idempotent request_id, cancel intent, busy 409."""

from __future__ import annotations

import pytest

from aiyykf.data.jobs import BusyError, JobStore


def test_same_request_id_returns_original_job() -> None:
    store = JobStore()
    j1, created1 = store.submit("req-1")
    j2, created2 = store.submit("req-1")
    assert created1 is True
    assert created2 is False
    assert j1.job_id == j2.job_id


def test_busy_new_request_raises() -> None:
    store = JobStore()
    store.submit("req-1")
    with pytest.raises(BusyError):
        store.submit("req-2")


def test_cancel_intent_then_late_success_becomes_cancelled() -> None:
    store = JobStore()
    job, _ = store.submit("req-1")
    store.request_cancel(job.job_id)
    assert job.cancel_requested is True
    assert job.state in ("accepted", "starting", "running")  # intent not terminal
    final = store.finish(job.job_id, state="succeeded")
    assert final.state == "cancelled"


def test_success_then_cancel_stays_succeeded() -> None:
    store = JobStore()
    job, _ = store.submit("req-1")
    store.finish(job.job_id, state="succeeded")
    final = store.request_cancel(job.job_id)
    assert final.state == "succeeded"
    assert final.cancel_requested is False
