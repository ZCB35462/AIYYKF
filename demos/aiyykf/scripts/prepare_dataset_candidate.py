"""Run with backend installed or PYTHONPATH=backend/src. Never activates a dataset."""

import argparse
import json
from pathlib import Path

from aiyykf.data.compatibility import prepare_candidate


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = prepare_candidate(args.source, args.destination)
    except (OSError, ValueError):
        print(json.dumps({"ok": False, "error": "无法创建候选，请检查源文件与目标是否已存在"}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": not report.validation_errors, "source_sha256": report.source_sha256,
        "candidate_sha256": report.candidate_sha256, "validation_errors": report.validation_errors,
        "activated": False}, ensure_ascii=False))
    return int(bool(report.validation_errors))


if __name__ == "__main__":
    raise SystemExit(main())
