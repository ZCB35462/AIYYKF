# Brief S10-policy-version — 制度跨生效日建模

## Goal
Model S10 policy effective dates so retrieval/answer can show version applicability.

## Deliverables
1. `knowledge/versions.py` — parse `effective_range`, `applicability_event`, `transition_rule`; `resolve_applicable(docs, as_of, event) -> list`
2. Tests: cross-version leave question at boundary dates; conflict shown not hidden
3. Wire optional `as_of` into `answer_policy_question` citations (`version`, `effective_range`)
4. retail-v1.json S10 status → partial with pointer to tests

## Constraints
TDD; suite green. No git. No subagents.
Report task-S10-report.md. Ledger `Task S10-version: complete (...)`
