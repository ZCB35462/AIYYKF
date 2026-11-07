"""Holdout real-eval CLI — thin shell over aiyykf.improvement.eval_suites.

Profile semantics:
  real    — API key present, dry_run=False → real model used
  stub    — dry_run=True (or explicit --profile stub) → stub answers, no score claim
  not_run — no API key and not dry_run → all cases skipped, score 0
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # demos/aiyykf
BACKEND_SRC = ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from aiyykf.improvement.eval_suites import (  # noqa: E402
    HoldoutRunConfig,
    load_env_file,
    run_eval,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Real-eval runner (holdout/dev/rag suites)")
    parser.add_argument(
        "--suite",
        choices=["holdout", "dev", "rag"],
        default="holdout",
        help="eval bank: holdout (hidden hashes) / dev (inline expected) / rag (doc citations)",
    )
    parser.add_argument("--dry-run", action="store_true", help="stub profile, no real model")
    parser.add_argument("--profile", choices=["real", "stub", "not_run"], default=None)
    parser.add_argument("--limit", type=int, default=None, help="max cases to run")
    parser.add_argument("--cases", nargs="+", default=None, help="specific case_ids")
    parser.add_argument("--output", default=None, help="output filename in reports/eval/")
    parser.add_argument("--env-file", default=None, help="path to .env")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    env_file = Path(args.env_file) if args.env_file else ROOT / ".env"
    load_env_file(env_file)

    cfg = HoldoutRunConfig(
        profile=args.profile,
        limit=args.limit,
        case_ids=tuple(args.cases) if args.cases else None,
        dry_run=args.dry_run,
        output_name=args.output or f"{args.suite}-run.json",
    )
    report = run_eval(cfg, suite_name=args.suite, root=ROOT)
    print(f"suite={report.get('suite')}  profile={report['profile']}  score={report['score']}  "
          f"pass={report['n_pass']}/{report['n_total']}  "
          f"skip={report['n_skip']}  error={report['n_error']}  "
          f"embedding={report.get('embedding_profile')}")
    print(f"report: {report.get('_output_path')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
