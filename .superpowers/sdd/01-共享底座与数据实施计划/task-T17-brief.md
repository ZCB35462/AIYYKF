# Brief T17-eval — 评测 runner 与保留集

## Context
Plan 05: separate automatic checks vs real model vs human. Protected holdout answers not visible to agent tools.

## Deliverables
1. `eval/runner.py` (or `improvement/evaluation_runner.py`) — `run_suite(cases, invoke_fn, gate) -> EvalReport`
2. `eval/dev_cases.json` + `eval/holdout_cases.json` (holdout answers hashed in `eval/holdout_hashes.json`)
3. `tests/test_eval_runner.py` — skipped ≠ pass; all-reject not high score; bind report to candidate_hash
4. `scripts/verify-core.ps1` optional smoke

## Rules (plan 05)
- 没实际运行不打通过
- 全拒答不得高分；失败/未运行单独分母
- LLM judge 与被测隔离（stubs OK for unit)
- 不移用历史 10 题成绩

## Constraints
- TDD; suite green
- No real API required for unit tests
- No git. No subagents.

## Report
task-T17-report.md in sdd folder
Ledger: `Task T17: complete (...)`
