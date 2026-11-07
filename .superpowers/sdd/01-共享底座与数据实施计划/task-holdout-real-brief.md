# Brief holdout-real-run — holdout 真跑评测通道

## Goal
Wire evaluation_runner + holdout hashes to real invoke (DeepSeek tools) without leaking plaintext answers.

## Deliverables
1. `scripts/run-holdout-eval.ps1` + `run_holdout_eval.py`
   - load holdout_cases + hashes
   - invoke_fn = real AnalysisRunner/ModelGateway tool path OR knowledge answer
   - hash_gate scoring; write `reports/eval/holdout-run.json` (no plaintext expected)
2. Optional dry-run mode with stub (must mark `profile: stub` not claim real score)
3. Tests for CLI/config loading (not full 20-case model run in unit tests)

## Constraints
No plaintext answers in repo outputs. If no API key → `not_run`.
No git. No subagents. Ledger `Task holdout-real: complete (...)`
