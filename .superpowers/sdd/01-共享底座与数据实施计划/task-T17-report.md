# Task T17 report — 评测 runner 与保留集

## Status
complete

## What shipped
1. `backend/src/aiyykf/improvement/evaluation_runner.py`
   - `run_suite(cases, invoke_fn, gate) -> EvalReport`（keyword: `candidate_hash`, `suite_id`）
   - `EvalCase` / `CasePrompt` / `InvokeResult` / `GateResult` / `CaseOutcome` / `EvalReport`
   - `SkippedCase`：invoke 未实际执行时抛出 → `status=skip`
   - `exact_match_gate`（默认）与 `hash_gate(hashes)`（保留集，不加载明文答案）
   - `hash_answer` = SHA-256(normalized strip)
   - `load_cases` / `load_holdout_hashes` / `suite_hash`
2. `demos/aiyykf/eval/dev_cases.json` — 5 条开发题（含 2 条负例/拒答），expected 明文可见
3. `demos/aiyykf/eval/holdout_cases.json` — 6 条保留题，**无明文 expected**
4. `demos/aiyykf/eval/holdout_hashes.json` — case_id → SHA-256(expected)
5. `backend/tests/test_eval_runner.py` — 10 tests
6. `demos/aiyykf/scripts/verify-core.ps1` — 确定性 smoke；skip ≠ pass；真实模型/Server/人工明确列 NOT COVERED

## Plan-05 rules → how enforced
| Rule | Mechanism |
|---|---|
| 没实际运行不打通过 | `SkippedCase` → `status=skip`；`n_skip` 计入 `score` 分母；`overall_pass` 要求 `n_pass == n_total`，全 skip 时 `n_pass=0` 且 `can_claim_high_score=False` |
| 全拒答不得高分 | `all_rejected = n_run>0 and n_refused==n_run` → `can_claim_high_score=False`、`overall_pass=False`；拒答记 `status=refused` 不计 pass |
| 失败/未运行单独分母 | `pass_rate_given_run = n_pass/n_run`（只含实际跑过）；`skip_rate = n_skip/n_total`；`error` 单独计数 |
| LLM judge 与被测隔离 | `invoke_fn` 只收 `CasePrompt`（无 expected 字段）；`gate` 才拿 `EvalCase`（含 expected）。holdout 用 `hash_gate` 比对哈希，明文答案不进 runner |
| 不移用历史成绩 | `EvalReport` 绑定 `candidate_hash` + `suite_hash`（题集内容哈希）；换候选/换题集 hash 均变，旧分数不可复用 |

## Tests (TDD: RED → GREEN)
`tests/test_eval_runner.py` — 10/10:
- `test_skipped_case_is_not_counted_as_pass`
- `test_all_skipped_cannot_pass`
- `test_all_reject_is_not_high_score`
- `test_correct_rejection_on_reject_case_counts_as_pass`
- `test_report_binds_candidate_hash`
- `test_failures_and_unrun_use_separate_denominators`
- `test_invoke_fn_does_not_receive_expected_answers`
- `test_holdout_cases_have_no_plaintext_answers`
- `test_hash_gate_scores_holdout_without_plaintext`
- `test_dev_and_holdout_suite_files_load`

## Test line
```
169 passed, 2 warnings in 15.18s   (baseline 159 + 10 new)
```
`powershell -ExecutionPolicy Bypass -File demos/aiyykf/scripts/verify-core.ps1` → OK (deterministic core only), 169 passed.

## Constraints honoured
- TDD: tests written first, ImportError RED, then implementation GREEN
- suite green (169/169)
- No real API required for unit tests (stubs only)
- No git, no subagents

## Notes / not claimed
- dev 5 + holdout 6 are fixture-scale, not the plan-05 40/36 acceptance suites
- holdout plaintext answers intentionally not stored in repo; hashes only. Re-derive plaintext offline if a semantic judge needs it — by design agent tools cannot read them
- `verify-core.ps1` needs `-ExecutionPolicy Bypass` on this machine (default policy blocks local scripts)
