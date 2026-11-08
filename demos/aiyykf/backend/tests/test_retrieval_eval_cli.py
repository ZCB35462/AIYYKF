"""T17 检索评测 CLI 的测试 —— **跑保留集的那条路必须真的拦得住**。

守三件事：

1. `--split holdout` 跑之前会核对冻结记录与保留集哈希
2. 保留集**只跑**冻结默认 + 协议登记过的对照
3. **调参脚本不接受保留集** —— 不给「在调参时偷看保留集」留后门
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
EVAL_DIR = ROOT / "eval"
SCRIPTS = ROOT / "scripts"


def _run(script: str, *args: str) -> subprocess.CompletedProcess:
    """跑脚本并**按字节**取输出。

    Windows 上子进程的 stdout 默认是 GBK（cp936），
    用 `encoding="utf-8"` 去解码会抛 UnicodeDecodeError ——
    那是**解码器选错了**，不是脚本坏了。
    所以这里拿 bytes，回来自己按 utf-8 / gbk 依次试。
    """
    import os

    e = dict(os.environ)
    e["PYTHONPATH"] = str(BACKEND / "src")
    e["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        cwd=str(BACKEND),
        capture_output=True,
        timeout=300,
        env=e,
    )
    return subprocess.CompletedProcess(
        proc.args,
        proc.returncode,
        _decode(proc.stdout),
        _decode(proc.stderr),
    )


def _decode(raw: bytes) -> str:
    if raw is None:
        return ""
    for enc in ("utf-8", "gbk", "cp936", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def test_the_dev_split_runs_and_reports_both_protocols() -> None:
    r = _run("run_retrieval_eval.py", "--split", "dev")
    assert r.returncode == 0, r.stderr[-3000:]
    assert "split=dev" in r.stdout
    out = json.loads(
        (ROOT / "reports" / "eval" / "rag-retrieval-dev-20261108.json").read_text(
            encoding="utf-8"
        )
    )
    assert out["split"] == "dev"
    assert out["dev_suite_hash"]
    assert out["holdout_suite_hash"]
    assert out["runs"]
    metrics = out["runs"][0]["metrics"]
    assert "macro" in metrics and "micro" in metrics


def test_the_holdout_split_runs_the_default_and_the_registered_controls() -> None:
    r = _run("run_retrieval_eval.py", "--split", "holdout")
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(
        (ROOT / "reports" / "eval" / "rag-retrieval-holdout-20261108.json").read_text(
            encoding="utf-8"
        )
    )
    assert out["split"] == "holdout"
    # 冻结记录必须在报告里
    assert out["frozen_default"]["default_fingerprint"]
    roles = [run["role"] for run in out["runs"]]
    assert roles[0] == "frozen-default"
    assert set(roles) <= {"frozen-default", "allowed-control"}
    # 默认必须被跑
    from aiyykf.improvement.retrieval_protocol import load_protocol

    p = load_protocol(EVAL_DIR / "retrieval_protocol.yaml")
    assert out["runs"][0]["profile_id"] == p.default.profile_id


def test_the_holdout_run_records_the_anchor_metric() -> None:
    """**保留集带源区间锚点** —— 所以 anchor_recall 必须被测到（不是 None）。"""
    r = _run("run_retrieval_eval.py", "--split", "holdout")
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(
        (ROOT / "reports" / "eval" / "rag-retrieval-holdout-20261108.json").read_text(
            encoding="utf-8"
        )
    )
    metrics = out["runs"][0]["metrics"]
    assert metrics["anchor_recall@k"] is not None, metrics
    assert metrics["macro"]["anchor_recall@k"] is not None, metrics
    assert metrics["micro"]["anchor_recall@k"] is not None, metrics


def test_the_holdout_run_can_skip_the_controls() -> None:
    r = _run("run_retrieval_eval.py", "--split", "holdout", "--no-controls",
             "--out", str(ROOT / "reports" / "eval" / "_t17_holdout_default_only.json"))
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(
        (ROOT / "reports" / "eval" / "_t17_holdout_default_only.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(out["runs"]) == 1
    assert out["runs"][0]["role"] == "frozen-default"


def test_the_tuning_script_refuses_the_holdout_split() -> None:
    """**不给「在调参脚本里跑保留集」留后门。**

    调参在开发集上做；保留集只能走 run_retrieval_eval.py --split holdout，
    那条路会核对冻结记录与题面哈希。
    """
    r = _run("tune_retrieval.py", "--cases", "rag_holdout_cases.json")
    assert r.returncode != 0, r.stdout[-2000:]
    assert "保留集" in (r.stderr + r.stdout)


def test_a_tampered_frozen_default_blocks_the_holdout_run() -> None:
    """**改默认就跑不了保留集** —— 那次的成绩不是泛化证据。"""
    import shutil
    import tempfile

    frozen = EVAL_DIR / "retrieval_default_frozen.json"
    original = frozen.read_text(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp()) / "frozen.json"
    raw = json.loads(original)
    raw["default_fingerprint"] = "0" * 64
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        r = _run("run_retrieval_eval.py", "--split", "holdout", "--frozen", str(tmp))
        assert r.returncode != 0, r.stdout[-2000:]
        assert "冻结" in (r.stderr + r.stdout)
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)
