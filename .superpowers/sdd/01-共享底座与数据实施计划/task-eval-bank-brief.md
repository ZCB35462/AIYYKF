# Brief eval-bank-expand — 评测题库扩充

## Goal
Grow toward plan-05 ChatBI 40 / RAG 36 without claiming full bank until content is real.

## Deliverables
1. Expand `eval/dev_cases.json` to ≥20 ChatBI-style cases (metrics M01–M06 focus + reject cases)
2. Expand `eval/holdout_cases.json` + `holdout_hashes.json` to ≥15 with hashes
3. `eval/rag_dev_cases.json` ≥10 policy questions with expected doc_id / expect_reject
4. Tests: JSON schema, hash consistency, no plaintext in holdout
5. Update acceptance-matrix: bank size factual; if <40/36 say so

## Constraints
TDD; suite green. Expected answers hand-checked. No git. No subagents.
Report task-eval-bank-report.md. Ledger `Task eval-bank: complete (...)`
