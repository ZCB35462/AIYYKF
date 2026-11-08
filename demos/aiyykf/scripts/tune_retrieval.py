#!/usr/bin/env python
"""T53: 跑检索参数网格 + RRF vs 加权融合对比。

用法：

    cd demos/aiyykf/backend
    PYTHONPATH=src python ../scripts/tune_retrieval.py

**输出**

- reports/eval/rag-retrieval-grid-20261108.json —— 网格原始数据
- stdout —— Markdown 对比表（**全部行，包括更差的行**）

**这个脚本只跑开发集。**

调参在开发集上做，这是它该待的地方。
**保留集有另一条路**：`scripts/run_retrieval_eval.py --split holdout` ——
那条路受协议约束（默认已冻结、只跑登记过的对照、题面有哈希）。

为什么分开：

- 这个脚本**可以**随便调 —— 它就是为了找出最优配置而存在的。
- 保留集那条路**不可以**随便调 —— 一旦看着保留集调参，
  它就不是保留集了，报出去的就不是泛化能力。

`--cases` 可以指定别的题集文件名，但**默认只指开发集**。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from aiyykf.core.assets import corpus_dir  # noqa: E402
from aiyykf.improvement.retrieval_eval import load_retrieval_cases  # noqa: E402
from aiyykf.improvement.retrieval_tuner import (  # noqa: E402
    build_grid,
    grid_to_markdown,
    run_retrieval_grid,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="检索参数网格扫描")
    parser.add_argument("--eval-dir", default=str(REPO_ROOT / "eval"))
    parser.add_argument(
        "--cases",
        default="rag_dev_cases.json",
        help="题集文件名。默认开发集；保留集请走 run_retrieval_eval.py --split holdout",
    )
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "reports" / "eval" / "rag-retrieval-grid-20261108.json"),
    )
    args = parser.parse_args()

    if args.cases == "rag_holdout_cases.json":
        # **不给「在调参脚本里跑保留集」留后门** ——
        # 保留集必须走 run_retrieval_eval.py --split holdout，
        # 那条路会核对冻结记录与题面哈希。
        print(
            "拒绝：调参脚本不接受保留集。"
            "请用 scripts/run_retrieval_eval.py --split holdout",
            file=sys.stderr,
        )
        return 2

    cases = load_retrieval_cases(Path(args.eval_dir), filename=args.cases)
    grid = build_grid()
    rows = run_retrieval_grid(cases=cases, corpus_dir=corpus_dir(), grid=grid, k=args.k)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "profile_id": "E2-rrf/hash-v1",
                "embedding_profile": "hash-v1",
                "k": args.k,
                "rows": [r.as_dict() for r in rows],
                "grid": [g.as_dict() for g in grid],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(grid_to_markdown(rows, k=args.k))
    print("")
    print(f"原始数据：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
