#!/usr/bin/env python
"""T17: 检索层评测 runner —— **带保留集纪律的**那一版。

用法::

    cd demos/aiyykf/backend
    PYTHONPATH=src python ../scripts/run_retrieval_eval.py --split dev
    PYTHONPATH=src python ../scripts/run_retrieval_eval.py --split holdout

**两种 split 的差别不是「跑哪份题」，是「能不能调」。**

- `--split dev`：开发集。**调参随便调**，网格全跑，全行都留。
- `--split holdout`：保留集。
  - 必须先有**冻结记录**（`retrieval_default_frozen.json`），且当前默认
    与冻结记录**一致** —— 不一致就报错，因为那说明跑之前动过默认。
  - 只允许跑**冻结默认 + 协议里登记过的必要对照**。
    没登记的 profile 一律拒绝 —— 那就是拿保留集调参。
  - 跑之前先**核对保留集哈希**：题面被改过就报错。

**为什么保留集要有这些约束**

保留集存在的唯一理由是「证明这��东西在没见过的题上也行」。
一旦允许看着保留集调参，它就变成第二个开发集，
最后报出去的就不是泛化能力，而是「见过题的最好表现」。

**这个脚本不自己改配置** —— 它只做「跑」与「拦」。
调参在 `scripts/tune_retrieval.py`（开发集那条路）。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # demos/aiyykf
BACKEND_SRC = ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from aiyykf.core.assets import corpus_dir  # noqa: E402
from aiyykf.improvement.retrieval_eval import (  # noqa: E402
    load_retrieval_cases,
    run_retrieval_eval,
)
from aiyykf.improvement.retrieval_protocol import (  # noqa: E402
    FROZEN_DEFAULT_FILENAME,
    PROTOCOL_FILENAME,
    ProtocolError,
    assert_disjoint_splits,
    load_frozen_default,
    load_holdout_hashes,
    load_protocol,
    load_raw_cases,
    suite_hash,
    verify_frozen,
    verify_holdout_hashes,
)
from aiyykf.knowledge.pipeline import (  # noqa: E402
    PROFILE_E0,
    PROFILE_E2,
    PROFILE_E3,
    RetrievalProfile,
)


def _profile_for(protocol_default, embedding_profile=None, rerank_profile=None):
    """按 protocol 里登记的 profile_id 造出 `RetrievalProfile`。"""
    pid = protocol_default.profile_id
    if pid == "E0-bm25":
        return PROFILE_E0
    if pid == "E2-rrf/hash-v1":
        return PROFILE_E2
    if pid.startswith("E3-rerank"):
        return PROFILE_E3
    raise ProtocolError(f"protocol default profile_id is not runnable: {pid!r}")


def _control_profile(control):
    pid = control.profile_id
    if pid == "E2-rrf/hash-v1":
        return PROFILE_E2
    if pid.startswith("E3-rerank"):
        return PROFILE_E3
    if pid == "E0-bm25":
        return PROFILE_E0
    raise ProtocolError(f"control profile_id is not runnable: {pid!r}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="检索层评测 runner（开发集可调 / 保留集受协议约束）"
    )
    p.add_argument(
        "--split",
        choices=["dev", "holdout"],
        default="dev",
        help="dev=开发集（可调参）；holdout=保留集（只跑冻结默认+登记对照）",
    )
    p.add_argument("--eval-dir", default=str(ROOT / "eval"))
    p.add_argument(
        "--protocol",
        default=str(ROOT / "eval" / PROTOCOL_FILENAME),
        help="检索实验协议文件",
    )
    p.add_argument(
        "--frozen",
        default=str(ROOT / "eval" / FROZEN_DEFAULT_FILENAME),
        help="冻结默认记录（holdout split 必读）",
    )
    p.add_argument("--k", type=int, default=None, help="top-k（默认取协议里的值）")
    p.add_argument(
        "--out",
        default=None,
        help="报告输出路径（默认写 reports/eval/）",
    )
    p.add_argument(
        "--no-controls",
        action="store_true",
        help="holdout split 下连登记过的对照也不跑（只跑冻结默认）",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    eval_dir = Path(args.eval_dir)
    protocol = load_protocol(args.protocol)

    dev_raw = load_raw_cases(eval_dir / protocol.dev_cases_file)
    holdout_raw = load_raw_cases(eval_dir / protocol.holdout_cases_file)

    # --- 开发集与保留集必须真的分开 ---
    assert_disjoint_splits(
        dev_cases=dev_raw["cases"], holdout_cases=holdout_raw["cases"]
    )

    k = args.k if args.k is not None else protocol.default.top_k

    if args.split == "dev":
        cases = load_retrieval_cases(
            eval_dir, filename=protocol.dev_cases_file
        )
        profiles = [(_profile_for(protocol.default), "frozen-default")]
        report_kind = "dev"
    else:
        # --- 保留集：先验纪律，再跑 ---
        frozen = load_frozen_default(args.frozen)
        verify_frozen(protocol=protocol, frozen=frozen)
        hashes = load_holdout_hashes(eval_dir / protocol.holdout_hashes_file)
        verify_holdout_hashes(cases=holdout_raw["cases"], hashes=hashes)
        protocol.assert_allowed_on_holdout(protocol.default.profile_id)
        cases = load_retrieval_cases(
            eval_dir, filename=protocol.holdout_cases_file
        )
        profiles = [(_profile_for(protocol.default), "frozen-default")]
        if not args.no_controls:
            for c in protocol.allowed_controls:
                protocol.assert_allowed_on_holdout(c.profile_id)
                profiles.append((_control_profile(c), "allowed-control"))
        report_kind = "holdout"

    runs = []
    for profile, role in profiles:
        rep = run_retrieval_eval(
            corpus_dir=corpus_dir(),
            cases=cases,
            profile=profile,
            k=k,
            strategy_id=protocol.default.strategy_id,
            max_chars=protocol.default.max_chars,
            overlap=protocol.default.overlap,
        )
        d = rep.as_dict()
        d["role"] = role
        runs.append(d)

    dev_hash = suite_hash(dev_raw["cases"])
    holdout_hash = suite_hash(holdout_raw["cases"])
    doc = {
        "report_kind": report_kind,
        "protocol_id": protocol.protocol_id,
        "protocol_version": protocol.version,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "split": args.split,
        "k": k,
        "dev_suite_hash": dev_hash,
        "holdout_suite_hash": holdout_hash,
        "default_fingerprint": protocol.default.fingerprint(),
        "runs": runs,
    }
    if args.split == "holdout":
        doc["frozen_default"] = load_frozen_default(args.frozen).as_dict()

    out = (
        Path(args.out)
        if args.out
        else ROOT
        / "reports"
        / "eval"
        / f"rag-retrieval-{report_kind}-20261108.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"split={report_kind}  protocol={protocol.protocol_id}  k={k}")
    print(f"dev_suite_hash   = {dev_hash}")
    print(f"holdout_suite_hash= {holdout_hash}")
    for d in runs:
        m = d["metrics"]
        print(
            f"  [{d['role']}] {d['profile_id']}  "
            f"hit={m['hit_rate@k']:.4f}  "
            f"macro recall={m['macro']['recall@k']:.4f}  "
            f"macro anchor_recall="
            f"{'n/a' if m['macro']['anchor_recall@k'] is None else format(m['macro']['anchor_recall@k'], '.4f')}  "
            f"macro precision={m['macro']['precision@k']:.4f}  "
            f"macro mrr={m['macro']['mrr@k']:.4f}  "
            f"macro ndcg={m['macro']['ndcg@k']:.4f}"
        )
    print(f"报告：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
