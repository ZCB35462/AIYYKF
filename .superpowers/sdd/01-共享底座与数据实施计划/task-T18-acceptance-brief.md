# Brief T18-acceptance — 交付验收与证据刷新

## Goal
Honest acceptance package for portfolio: what passes, what is partial, how to reproduce.

## Deliverables
1. `demos/aiyykf/reports/acceptance-matrix.md` — rows: env, ChatBI, Agent, RAG, ChangeHint, release gate, feedback, scenarios, admin UI, eval, trajectories. Columns: auto/manual/real-model status, evidence path, known gaps
2. Refresh `evidence-index.md` with S01-S10, T19, admin UI, 300 tests
3. `scripts/acceptance-smoke.ps1` — runs pytest + optional probes; exit non-zero on failure
4. Do not invent 40/36 or production embedding

## Constraints
Chinese; no git; no subagents; honesty first.
Report task-T18-acceptance-report.md. Ledger `Task T18-acceptance: complete (...)`
