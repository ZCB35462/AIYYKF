"""数据生成 worker 的进程边界契约（T03）。

计划 01 T03 点名的入口一直不存在：

    `python -m aiyykf.data.worker --job-id UUID`

实际实现是 API 进程里的 `threading.Thread` —— 没有进程边界，
就没有 owner token、没有 CAS、没有「崩溃后遗留的 READY」。

这些测试盯住的是**保证**，不是实现细节：

  · 同一个 job 只能被一个 worker 认领（CAS）
  · 同一时刻只能有一个活动任务
  · 取消意图先到，则拒绝迟到成功
  · 启动/生成失败必须落到显式终态，不能永远停在 running
  · 崩溃遗留的 READY（owner 已死）不能发布
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from aiyykf.data.worker import (
    WorkerError,
    claim_job,
    open_job_db,
    reclaim_orphaned_jobs,
    request_cancel,
    run_job,
    submit_job,
)


@pytest.fixture()
def job_db(tmp_path: Path) -> sqlite3.Connection:
    conn = open_job_db(tmp_path / "jobs.sqlite")
    yield conn
    conn.close()


def _submit(conn, request_id="r1", name="demo", seed=42, template="toy-v1"):
    return submit_job(
        conn, request_id=request_id, dataset_name=name, seed=seed, template=template
    )


def test_submit_returns_an_accepted_job(job_db) -> None:
    view = _submit(job_db)
    assert view["state"] == "accepted"
    assert view["phase"] == "queued"
    assert view["job_id"]


def test_same_request_id_is_idempotent(job_db) -> None:
    """同一 request_id 必须返回原任务，而不是开第二个。"""
    first = _submit(job_db)
    second = _submit(job_db)
    assert second["job_id"] == first["job_id"]


def test_only_one_active_job(job_db) -> None:
    """一个任务在飞的时候，第二个任务必须被拒。"""
    first = _submit(job_db, request_id="r1")
    claim_job(job_db, first["job_id"], "tok-A")
    with pytest.raises(WorkerError, match="another job is active"):
        _submit(job_db, request_id="r2")


def test_owner_token_cas_refuses_a_second_worker(job_db) -> None:
    """CAS：同一个 job 只能被认领一次。"""
    job = _submit(job_db)
    claim_job(job_db, job["job_id"], "tok-A")
    with pytest.raises(WorkerError, match="not claimable"):
        claim_job(job_db, job["job_id"], "tok-B")


def test_running_a_job_reaches_a_terminal_state(job_db, tmp_path) -> None:
    job = _submit(job_db)
    final = run_job(job_db, job["job_id"], owner_token="tok-A", root=tmp_path)
    assert final["state"] == "succeeded"
    assert final["candidate_id"]


def test_cancel_intent_refuses_a_late_success(job_db, tmp_path) -> None:
    """取消意图先到 —— 迟到成功必须被拒成 cancelled。"""
    job = _submit(job_db)
    request_cancel(job_db, job["job_id"])
    final = run_job(job_db, job["job_id"], owner_token="tok-A", root=tmp_path)
    assert final["state"] == "cancelled"


def test_generation_failure_lands_in_failed_not_running(job_db, tmp_path) -> None:
    """启动失败必须写 failed，不能永远停在 running。"""
    job = _submit(job_db, template="no-such-template")
    final = run_job(job_db, job["job_id"], owner_token="tok-A", root=tmp_path)
    assert final["state"] == "failed"
    assert final["safe_error"]


def test_orphaned_ready_job_cannot_be_published(job_db) -> None:
    """崩溃遗留的 READY：owner 已死，不能发布，必须可被回收。"""
    job = _submit(job_db)
    claim_job(job_db, job["job_id"], "tok-dead")
    # 模拟 worker 崩溃：owner 进程不存在了
    job_db.execute(
        "UPDATE data_jobs SET owner_pid = ? WHERE job_id = ?", (999999, job["job_id"])
    )
    job_db.commit()

    reclaimed = reclaim_orphaned_jobs(job_db)
    assert job["job_id"] in reclaimed
    row = job_db.execute(
        "SELECT state FROM data_jobs WHERE job_id = ?", (job["job_id"],)
    ).fetchone()
    assert row["state"] == "interrupted"


def test_orphaned_job_with_a_live_owner_is_not_reclaimed(job_db) -> None:
    """owner 还活着就不能回收 —— 回收会把活任务打断。"""
    import os

    job = _submit(job_db)
    job_db.execute(
        "UPDATE data_jobs SET owner_pid = ? WHERE job_id = ?",
        (os.getpid(), job["job_id"]),
    )
    job_db.commit()
    assert reclaim_orphaned_jobs(job_db) == []


def test_cli_entry_point_exists_and_runs(job_db, tmp_path, cli_env) -> None:
    """计划点名的命令必须真的能跑。"""
    job = _submit(job_db)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "aiyykf.data.worker",
            "--job-id",
            job["job_id"],
            "--db-path",
            str(Path(job_db.execute("PRAGMA database_list").fetchone()[2])),
            "--root",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        env=cli_env,
    )
    assert result.returncode == 0, result.stderr
    assert "succeeded" in result.stdout


def test_cli_reports_a_missing_job_without_a_traceback(job_db, tmp_path, cli_env) -> None:
    """不存在的 job_id 必须是干净的错误退出，不是堆栈。"""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "aiyykf.data.worker",
            "--job-id",
            "00000000-0000-0000-0000-000000000000",
            "--db-path",
            str(Path(job_db.execute("PRAGMA database_list").fetchone()[2])),
            "--root",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        env=cli_env,
    )
    assert result.returncode == 2
    assert "WORKER_ERROR" in result.stderr
    assert "Traceback" not in result.stderr
