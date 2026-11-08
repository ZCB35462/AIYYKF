#!/usr/bin/env python
"""T53: 跑检索参数网格 + RRF vs 加权融合对比。

用法：

    cd demos/aiyykf/backend
    PYTHONPATH=src python ../scripts/tune_retrieval.py

**输出**

- reports/eval/rag-retrieval-grid-20261108.json —— 网格原始数据
- stdout —— Markdown 对比表（**全部行，包括更差的行**）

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
    parser.add_argument("--cases", default="rag_dev_cases.json")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "reports" / "eval" / "rag-retrieval-grid-20261108.json"),
    )
    args = parser.parse_args()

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
