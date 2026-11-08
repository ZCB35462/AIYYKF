#!/usr/bin/env python
"""T17/A16：跑**候选召回 vs 打包丢失**的分别归因。

回应计划 03 第 199 行：

> 候选外漏召回与 packed 时丢失分别归因。

**为什么需要这个脚本**

「召回率低」不是一个可执行的下一步：

- 丢在**候选阶段** → 改检索参数 / embedding / 候选深度
- 丢在**打包阶段** → 改去重策略 / 上下文预算 / 块长

这两件事的动作完全不同。合并成一个数，报出来的就是「Recall@k = 0.9」，
然后**所有人都会去调检索参数** —— 而可能检索一点问题都没有，
是打包时把同一文档的第二个块按 doc 去重扔掉了。

用法::

    cd demos/aiyykf/backend
    PYTHONPATH=src python ../scripts/run_retrieval_attribution.py --split holdout
    PYTHONPATH=src python ../scripts/run_retrieval_attribution.py --split dev --dedup-by-doc

输出：`reports/eval/rag-attribution-<split>-20261108.json`
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # demos/aiyykf
BACKEND_SRC = ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from aiyykf.core.assets import corpus_dir  # noqa: E402
from aiyykf.improvement.retrieval_attribution import attribute_run  # noqa: E402
from aiyykf.improvement.retrieval_eval import load_retrieval_cases  # noqa: E402
from aiyykf.improvement.retrieval_protocol import (  # noqa: E402
    assert_disjoint_splits,
    load_raw_cases,
)
from aiyykf.knowledge.pipeline import PROFILE_E0  # noqa: E402

EVAL_DIR = ROOT / "eval"
REPORT_DIR = ROOT / "reports" / "eval"

SPLITS = {
    "dev": "rag_dev_cases.json",
    "holdout": "rag_holdout_cases.json",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="候选召回 vs 打包丢失的分别归因"
    )
    parser.add_argument("--split", choices=sorted(SPLITS), default="dev")
    parser.add_argument("--eval-dir", default=str(EVAL_DIR))
    parser.add_argument("--candidate-k", type=int, default=20)
    parser.add_argument("--packed-k", type=int, default=5)
    parser.add_argument(
        "--dedup-by-doc",
        action="store_true",
        help="打包阶段按 doc_id 去重（生产链路 answer.py 就是这么做的）",
    )
    parser.add_argument("--max-chars", type=int, default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    eval_dir = Path(args.eval_dir)
    filename = SPLITS[args.split]

    # **无论跑哪个 split，都先确认两个 split 不重叠** ——
    # 归因数据一旦和开发集混了，结论就不可信。
    dev_raw = load_raw_cases(eval_dir / SPLITS["dev"])
    hold_raw = load_raw_cases(eval_dir / SPLITS["holdout"])
    assert_disjoint_splits(dev_cases=dev_raw["cases"], holdout_cases=hold_raw["cases"])

    cases = load_retrieval_cases(eval_dir, filename)
    report = attribute_run(
        corpus_dir=corpus_dir(),
        cases=cases,
        profile=PROFILE_E0,
        candidate_k=args.candidate_k,
        packed_k=args.packed_k,
        dedup_by_doc=args.dedup_by_doc,
        max_chars=args.max_chars,
    )
    summary = report.summary()
    out_path = Path(
        args.out
        or (REPORT_DIR / f"rag-attribution-{args.split}-20261108.json")
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "split": args.split,
        "cases_file": filename,
        "dedup_by_doc": args.dedup_by_doc,
        "max_chars": args.max_chars,
        **report.as_dict(),
    }
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"split={args.split}  profile={summary['profile_id']}  "
          f"候选 k={summary['candidate_k']} / 打包 k={summary['packed_k']}  "
          f"dedup_by_doc={args.dedup_by_doc}")
    print(f"  锚点总数        = {summary['anchors_total']}")
    print(f"  候选召回到      = {summary['anchors_in_candidate']}  "
          f"(micro recall {summary['micro_candidate_recall']})")
    print(f"  打包后仍在      = {summary['anchors_in_packed']}  "
          f"(micro recall {summary['micro_packed_recall']})")
    print(f"  候选阶段丢      = {summary['candidate_miss']}  "
          f"({summary['loss_at_candidate']})")
    print(f"  **打包阶段丢**  = {summary['packing_loss']}  "
          f"({summary['loss_at_packing']})")
    print(f"  保留            = {summary['kept']}")
    print(f"  **瓶颈在**      = {report.dominant_bottleneck()}")
    print(f"报告：{out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
