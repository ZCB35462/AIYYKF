#!/usr/bin/env python
"""T54: 跑一次知识库体检，输出基线报告。

用法：

    cd demos/aiyykf/backend
    PYTHONPATH=src python ../scripts/knowledge_health.py

**输出**

- stdout —— Markdown 体检报告
- reports/knowledge-health-baseline.md —— 落盘的基线

"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from aiyykf.core.assets import corpus_dir  # noqa: E402
from aiyykf.knowledge.health import (  # noqa: E402
    health_report_to_markdown,
    run_knowledge_health,
)
from aiyykf.knowledge.vector import QdrantVectorStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="知识库体检")
    parser.add_argument("--corpus-dir", default=None)
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "reports" / "knowledge-health-baseline.md"),
    )
    args = parser.parse_args()

    root = Path(args.corpus_dir) if args.corpus_dir else corpus_dir()

    # 向量库能连上就测点数；连不上就报 None（**测不到不等于 0**）
    store = QdrantVectorStore()
    point_count = store.count() if store.available() else None

    report = run_knowledge_health(root, vector_point_count=point_count)
    md = health_report_to_markdown(report)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md + "\n", encoding="utf-8")
    print(md)
    print("")
    print(f"基线报告：{out}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
