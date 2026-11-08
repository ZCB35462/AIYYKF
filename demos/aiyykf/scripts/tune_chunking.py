#!/usr/bin/env python
"""T52: 跑切片参数网格，出一张完整对比表。

用法：

    cd demos/aiyykf/backend
    PYTHONPATH=src python ../scripts/tune_chunking.py

**输出**

- reports/eval/rag-chunking-grid-20261108.json —— 原始数据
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
from aiyykf.improvement.chunk_tuner import (  # noqa: E402
    DEFAULT_GRID,
    grid_to_markdown,
    run_heading_path_probe,
    run_grid,
)
from aiyykf.improvement.retrieval_eval import load_retrieval_cases  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="切片参数网格扫描")
    parser.add_argument("--eval-dir", default=str(REPO_ROOT / "eval"))
    parser.add_argument("--cases", default="rag_dev_cases.json")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "reports" / "eval" / "rag-chunking-grid-20261108.json"),
    )
    args = parser.parse_args()

    eval_dir = Path(args.eval_dir)
    cases = load_retrieval_cases(eval_dir, filename=args.cases)
    rows = run_grid(
        cases=cases,
        corpus_dir=corpus_dir(),
        grid=DEFAULT_GRID,
        k=args.k,
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "profile_id": "E2-rrf/hash-v1",
                "embedding_profile": "hash-v1",
                "rerank_profile": None,
                "k": args.k,
                "rows": [r.as_dict() for r in rows],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(grid_to_markdown(rows, k=args.k))
    print("")

    # **负向实验**：关掉 keep_heading_path 重跑
    probe = run_heading_path_probe(
        corpus_dir=corpus_dir(),
        eval_dir=Path(args.eval_dir),
        k=args.k,
    )
    probe_out = out.with_name(out.stem + "-heading-path-probe.json")
    probe_out.write_text(
        json.dumps(probe, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("## 负向实验：关掉 keep_heading_path")
    print("")
    on = probe["keep_heading_path=True"]
    off = probe["keep_heading_path=False"]
    print("| keep_heading_path | 块数 | Recall@%d | MRR@%d | nDCG@%d |" % (args.k, args.k, args.k))
    print("|---|---|---|---|---|")
    for label, d in (("true（开）", on), ("false（关）", off)):
        print(
            "| %s | %d | %.4f | %.4f | %.4f |"
            % (label, d["chunks"], d["recall@k"], d["mrr@k"], d["ndcg@k"]),
        )
    print("")
    print(f"原始数据：{out}")
    print(f"负向实验：{probe_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
