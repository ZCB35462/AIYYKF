# Brief eval-store-real — EvaluationStore 真校验

## Problem
`EvaluationStore.validate()` is a documented always-pass demo stub (T13/T17 deferred).

## Deliverables
1. `improvement/evaluation.py` — `validate()` must run real gates:
   - required asset hashes match candidate
   - suite_id registered and suite_hash matches
   - at least one case executed; fail if all skipped
   - gate_result: pass | fail | incomplete
2. Tests: always-pass stub replaced; fail path when suite missing / zero executed / hash mismatch
3. Keep compatibility: ValidationView fields unchanged

## Constraints
TDD; suite green (~300). No git. No subagents.
Report task-eval-store-real-report.md. Ledger `Task eval-store-real: complete (...)`
