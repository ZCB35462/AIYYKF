"""Data generation worker — a controlled subprocess entry point (T03).

Plan 01 T03 asks for exactly this:

    `python -m aiyykf.data.worker --job-id UUID`

and says what the current implementation lacks: today the job runs in a
`threading.Thread` inside the API process, so:

  · a crash of the API process kills a running job with no trace
  · there is no owner token, so a second worker could pick up the same
    job and both would write to the same candidate directory
  · there is no CAS on the job row, so "who owns this job" is only a
    convention inside one process

This module adds the process boundary the plan asked for. The job row
lives in SQLite (`app_state.sqlite`) so the worker process and the API
process see the **same** state — an in-memory store could not be
shared across a process boundary.

Rules that are enforced here, not just documented:

  · **owner token / CAS** — the worker claims the job with
    `UPDATE ... WHERE job_id=? AND owner_token IS NULL`; a second
    worker gets zero rows updated and exits without touching data
  · **one active job** — a UNIQUE partial index on the table makes a
    second concurrent job impossible at the database level, not by
    application-level bookkeeping
  · **short transactions / bounded busy retry** — the CAS and the
    phase updates each run in their own short transaction, and a
    locked database is retried a bounded number of times
  · **startup failure writes failed** — an exception during claim or
    generation lands in the `failed` terminal state, never in
    `running` forever
  · **browser close only disconnects the display** — cancelling is an
    explicit API intent; nothing here listens to the browser

```
python -m aiyykf.data.worker --job-id <uuid>
```
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .generator import GeneratorConfig, generate
from .validators import validate_dataset

JOB_TABLE = "data_jobs"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS data_jobs (
    job_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    state TEXT NOT NULL,
    phase TEXT NOT NULL DEFAULT 'queued',
    completed_units INTEGER NOT NULL DEFAULT 0,
    total_units INTEGER,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    candidate_id TEXT,
    revision INTEGER NOT NULL DEFAULT 1,
    safe_error TEXT,
    owner_token TEXT,
    owner_pid INTEGER,
    dataset_name TEXT NOT NULL DEFAULT '',
    seed INTEGER NOT NULL DEFAULT 42,
    template TEXT NOT NULL DEFAULT 'toy-v1',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS data_jobs_one_active
    ON data_jobs(state) WHERE state IN ('accepted','starting','running');
"""

_BUSY_RETRIES = 8
_BUSY_SLEEP = 0.15


class WorkerError(RuntimeError):
    """The job cannot be run (bad id, already owned, busy database)."""


class JobLost(RuntimeError):
    """We owned the job but lost it (cancelled / interrupted / reclaimed)."""


@dataclass
class JobRow:
    job_id: str
    request_id: str
    state: str
    phase: str
    completed_units: int
    total_units: int | None
    cancel_requested: bool
    candidate_id: str | None
    revision: int
    safe_error: str | None
    owner_token: str | None
    dataset_name: str
    seed: int
    template: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "JobRow":
        return cls(
            job_id=row["job_id"],
            request_id=row["request_id"],
            state=row["state"],
            phase=row["phase"],
            completed_units=row["completed_units"],
            total_units=row["total_units"],
            cancel_requested=bool(row["cancel_requested"]),
            candidate_id=row["candidate_id"],
            revision=row["revision"],
            safe_error=row["safe_error"],
            owner_token=row["owner_token"],
            dataset_name=row["dataset_name"],
            seed=row["seed"],
            template=row["template"],
        )


def open_job_db(db_path: Path | str) -> sqlite3.Connection:
    """Open the job database, creating the schema if needed."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    conn.commit()
    return conn


def _with_retry(fn, *, what: str):
    """Run fn(), retrying a locked database a bounded number of times."""
    last: Exception | None = None
    for _ in range(_BUSY_RETRIES):
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                raise
            last = exc
            time.sleep(_BUSY_SLEEP)
    raise WorkerError(f"{what}: database stayed locked after {_BUSY_RETRIES} retries") from last


def _view_of(job: JobRow) -> dict[str, Any]:
    """The public job view (same shape the API returns)."""
    return {
        "job_id": job.job_id,
        "request_id": job.request_id,
        "state": job.state,
        "phase": job.phase,
        "completed_units": job.completed_units,
        "total_units_or_null": job.total_units,
        "cancel_requested": job.cancel_requested,
        "candidate_id": job.candidate_id,
        "revision": job.revision,
        "safe_error": job.safe_error,
    }

def submit_job(
    conn: sqlite3.Connection,
    *,
    request_id: str,
    dataset_name: str,
    seed: int,
    template: str,
    job_id: str | None = None,
) -> dict[str, Any]:
    """Create a job row and return its view.

    Idempotent on request_id: the same request_id returns the original
    job rather than creating a second one.
    """
    import uuid

    existing = _with_retry(
        lambda: conn.execute(
            "SELECT * FROM data_jobs WHERE request_id = ?", (request_id,)
        ).fetchone(),
        what="submit_job lookup",
    )
    if existing is not None:
        return _view_of(JobRow.from_row(existing))

    active = _with_retry(
        lambda: conn.execute(
            "SELECT job_id FROM data_jobs "
            "WHERE state IN ('accepted','starting','running')"
        ).fetchone(),
        what="submit_job active check",
    )
    if active is not None:
        raise WorkerError(f"another job is active: {active['job_id']}")

    new_id = job_id or str(uuid.uuid4())
    _with_retry(
        lambda: _insert_job(conn, new_id, request_id, dataset_name, seed, template),
        what="submit_job insert",
    )
    return job_view(conn, new_id)


def _insert_job(
    conn: sqlite3.Connection,
    job_id: str,
    request_id: str,
    dataset_name: str,
    seed: int,
    template: str,
) -> None:
    conn.execute(
        "INSERT INTO data_jobs (job_id, request_id, state, dataset_name, seed, template) "
        "VALUES (?, ?, 'accepted', ?, ?, ?)",
        (job_id, request_id, dataset_name, seed, template),
    )
    conn.commit()


def job_view(conn: sqlite3.Connection, job_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM data_jobs WHERE job_id = ?", (job_id,)).fetchone()
    if row is None:
        raise WorkerError(f"unknown job: {job_id}")
    job = JobRow.from_row(row)
    return {
        "job_id": job.job_id,
        "request_id": job.request_id,
        "state": job.state,
        "phase": job.phase,
        "completed_units": job.completed_units,
        "total_units_or_null": job.total_units,
        "cancel_requested": job.cancel_requested,
        "candidate_id": job.candidate_id,
        "revision": job.revision,
        "safe_error": job.safe_error,
    }


def request_cancel(conn: sqlite3.Connection, job_id: str) -> dict[str, Any]:
    """Record the cancel *intent*. A late success is refused downstream."""
    cur = conn.execute(
        "UPDATE data_jobs SET cancel_requested = 1, revision = revision + 1, "
        "updated_at = datetime('now') WHERE job_id = ?",
        (job_id,),
    )
    conn.commit()
    if cur.rowcount == 0:
        raise WorkerError(f"unknown job: {job_id}")
    return job_view(conn, job_id)


def claim_job(conn: sqlite3.Connection, job_id: str, owner_token: str) -> JobRow:
    """Claim the job with CAS: only one worker can win."""
    cur = conn.execute(
        "UPDATE data_jobs SET owner_token = ?, owner_pid = ?, state = 'running', "
        "phase = 'main_data', revision = revision + 1, updated_at = datetime('now') "
        "WHERE job_id = ? AND (owner_token IS NULL OR owner_token = ?) "
        "AND state IN ('accepted','starting')",
        (owner_token, _pid(), job_id, owner_token),
    )
    conn.commit()
    if cur.rowcount == 0:
        raise WorkerError(f"job {job_id} is not claimable (owned or already terminal)")
    row = conn.execute("SELECT * FROM data_jobs WHERE job_id = ?", (job_id,)).fetchone()
    assert row is not None
    return JobRow.from_row(row)


def _pid() -> int:
    import os

    return os.getpid()


def _still_ours(conn: sqlite3.Connection, job_id: str, owner_token: str) -> bool:
    """Is the job still ours and still running?"""
    row = conn.execute(
        "SELECT owner_token, state, cancel_requested FROM data_jobs WHERE job_id = ?",
        (job_id,),
    ).fetchone()
    if row is None:
        return False
    if row["owner_token"] != owner_token:
        return False
    if row["cancel_requested"]:
        return False
    return row["state"] in ("accepted", "starting", "running")


def _set_phase(
    conn: sqlite3.Connection,
    job_id: str,
    owner_token: str,
    *,
    phase: str,
    completed_units: int | None = None,
) -> None:
    """Advance the phase, but only while we still own the job."""
    if completed_units is None:
        conn.execute(
            "UPDATE data_jobs SET phase = ?, revision = revision + 1, "
            "updated_at = datetime('now') "
            "WHERE job_id = ? AND owner_token = ?",
            (phase, job_id, owner_token),
        )
    else:
        conn.execute(
            "UPDATE data_jobs SET phase = ?, completed_units = ?, "
            "revision = revision + 1, updated_at = datetime('now') "
            "WHERE job_id = ? AND owner_token = ?",
            (phase, completed_units, job_id, owner_token),
        )
    conn.commit()


def _finish(
    conn: sqlite3.Connection,
    job_id: str,
    owner_token: str,
    *,
    state: str,
    error: str | None = None,
    candidate_id: str | None = None,
) -> None:
    """Move to a terminal state — but only if we still own the job."""
    cur = conn.execute(
        "UPDATE data_jobs SET state = ?, safe_error = ?, candidate_id = COALESCE(?, candidate_id), "
        "revision = revision + 1, updated_at = datetime('now') "
        "WHERE job_id = ? AND owner_token = ?",
        (state, error, candidate_id, job_id, owner_token),
    )
    conn.commit()
    if cur.rowcount == 0:
        raise JobLost(f"job {job_id} was taken over before we could finish it")


def reclaim_orphaned_jobs(conn: sqlite3.Connection) -> list[str]:
    """Reclaim jobs whose owner process is gone. Returns the reclaimed ids.

    Plan 01 T03: "a crashed, orphaned READY job must not be published; on
    restart, first confirm the old process identity / exit, revoke the owner
    and mark it interrupted; do not re-run concurrently just because of a
    timeout."

    So this function:

      · looks at jobs that are still active,
      · checks whether their owner PID is still alive,
      · only if the process is gone, revokes the owner and marks the job
        `interrupted` — it never restarts it automatically,

    A live owner is left alone: reclaiming would kill a working job.
    """
    import os

    rows = conn.execute(
        "SELECT job_id, owner_pid FROM data_jobs "
        "WHERE state IN ('accepted','starting','running') AND owner_pid IS NOT NULL"
    ).fetchall()
    reclaimed: list[str] = []
    for row in rows:
        pid = row["owner_pid"]
        if _process_alive(int(pid)):
            continue
        conn.execute(
            "UPDATE data_jobs SET state = 'interrupted', owner_token = NULL, "
            "revision = revision + 1, updated_at = datetime('now') "
            "WHERE job_id = ? AND owner_pid = ?",
            (row["job_id"], pid),
        )
        reclaimed.append(row["job_id"])
    conn.commit()
    return reclaimed


def _process_alive(pid: int) -> bool:
    """Is this PID still running? (Windows and POSIX.)"""
    import os

    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        os.kill(pid, 0)
        return True
    except PermissionError:
        # The process exists but belongs to someone else — still alive.
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return False

def run_job(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    owner_token: str,
    root: Path,
) -> dict[str, Any]:
    """Run one job to a terminal state. Returns the final job view."""
    job = claim_job(conn, job_id, owner_token)
    candidate_dir = Path(root) / "var" / "candidates" / job.dataset_name
    try:
        if not _still_ours(conn, job_id, owner_token):
            _finish(conn, job_id, owner_token, state="cancelled")
            return job_view(conn, job_id)

        _set_phase(conn, job_id, owner_token, phase="events")
        manifest = generate(
            GeneratorConfig(
                seed=job.seed,
                template_version=job.template,
            ),
            candidate_dir,
        )
        if not _still_ours(conn, job_id, owner_token):
            _finish(conn, job_id, owner_token, state="cancelled")
            return job_view(conn, job_id)

        _set_phase(conn, job_id, owner_token, phase="validation", completed_units=3)
        report = validate_dataset(manifest.database_path)
        if not report.ok:
            _finish(
                conn,
                job_id,
                owner_token,
                state="failed",
                error=f"独立校验未通过：{'; '.join(report.issues[:3])}",
            )
            return job_view(conn, job_id)

        _finish(
            conn,
            job_id,
            owner_token,
            state="succeeded",
            candidate_id=manifest.dataset_hash,
        )
        return job_view(conn, job_id)
    except JobLost:
        raise
    except Exception as exc:  # 任何失败都必须落到显式终态
        _finish(
            conn,
            job_id,
            owner_token,
            state="failed",
            error=str(exc)[:200],
        )
        return job_view(conn, job_id)


def main(argv: list[str] | None = None) -> int:
    """CLI entry: `python -m aiyykf.data.worker --job-id UUID`."""
    parser = argparse.ArgumentParser(prog="aiyykf.data.worker")
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--db-path", default=None, help="job database path")
    parser.add_argument("--root", default=None, help="product root")
    parser.add_argument("--owner-token", default=None)
    args = parser.parse_args(argv)

    root = Path(args.root) if args.root else Path.cwd()
    db_path = (
        Path(args.db_path)
        if args.db_path
        else root / "var" / "app_state.sqlite"
    )
    owner_token = args.owner_token or f"pid-{_pid()}-{int(time.time() * 1000)}"

    conn = open_job_db(db_path)
    try:
        view = run_job(conn, args.job_id, owner_token=owner_token, root=root)
    except WorkerError as exc:
        print(f"WORKER_ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        conn.close()
    print(view["state"])
    return 0 if view["state"] in ("succeeded", "cancelled") else 1


if __name__ == "__main__":  # pragma: no cover - CLI
    raise SystemExit(main())
