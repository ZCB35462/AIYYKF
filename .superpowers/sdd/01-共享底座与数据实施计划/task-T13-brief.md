# Brief T13-release — 候选/验证/激活/回滚

## Context
AIYYKF shared base (plan 01 T13). Need controlled config release path: compile candidate → validate → activate/rollback. No frontend `eligible=true`.

## Deliverables
1. `core/releases.py` — `ReleaseManifest`, `ReleaseService.activate/rollback`, `ReleaseBlocked`
2. `improvement/candidates.py` — `compile_candidate(base, overrides, identity) -> CandidateView` (hash, revision)
3. `improvement/evaluation.py` — `validate_candidate(candidate_hash, suite_id) -> ValidationView` (gate_result)
4. `api/admin_config.py` — POST activate/rollback, GET list (admin capability)
5. `assets/catalogs/server-policy.yaml` — budget caps, no arbitrary URL/SQL tools
6. `tests/test_release.py`, `tests/test_candidate_dependency.py`

## Must-test (plan)
- READY marker without successful job → `ReleaseBlocked` match `JOB_NOT_SUCCEEDED`
- old hash validation after edit → cannot activate
- missing publish capability → denied
- activate requires expected_base_revision; mismatch 409/ReleaseBlocked
- rollback does not delete feedback/preferences

## Interfaces
- `compile_candidate(base, overrides, identity) -> CandidateView`
- `validate_candidate(candidate_hash, suite_id) -> ValidationView`
- `activate(candidate_hash, expected_base_revision, identity) -> ReleaseView`
- `rollback(release_id, expected_base_revision, identity) -> ReleaseView`

## Constraints
- TDD; suite green (~145)
- app_state / in-memory service OK for demo; hash = SHA-256 of canonical JSON
- No git. No subagents.

## Report
`D:\Program Files\AI\AIYYKF\.superpowers\sdd\01-共享底座与数据实施计划\task-T13-report.md`
Ledger: `Task T13: complete (...)`
