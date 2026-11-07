# Brief eval-bank-4036 — 题库补满 ChatBI 40 / RAG 36

## Goal
Grow eval banks to plan-05 counts with hand-checked honesty. Prefer quality reject cases over padding.

## Targets
- `eval/dev_cases.json` ChatBI-related: **40** total (can include reject; M01–M06 + period/scope/grain rules)
- `eval/holdout_cases.json` + `holdout_hashes.json`: keep no plaintext; aim ~**20+** consistent
- `eval/rag_dev_cases.json`: **36** (doc coverage 9 categories + reject + version/as_of cases)

## Rules
- Hand-checked expected values on toy/S01 fixtures only
- No invented scores; update acceptance-matrix to new counts
- TDD for bank schema/hash tests; suite green (~343)

No git. No subagents. Report task-eval-bank-4036-report.md. Ledger `Task eval-bank-4036: complete (...)`
