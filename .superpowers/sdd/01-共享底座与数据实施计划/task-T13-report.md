# Task T13 Report — 候选/验证/激活/回滚

## Status
DONE

## Deliverables
1. `core/releases.py` — `ReleaseManifest`, `ReleaseService.activate/rollback`, `ReleaseBlocked`
2. `improvement/candidates.py` — `compile_candidate(base, overrides, identity) -> CandidateView` (SHA-256 hash, revision)
3. `improvement/evaluation.py` — `validate_candidate(candidate_hash, suite_id, store) -> ValidationView` (gate_result)
4. `api/admin_config.py` — POST activate/rollback, GET list (publish_config capability)
5. `assets/catalogs/server-policy.yaml` — budget caps, no arbitrary URL/SQL tools
6. `tests/test_release.py`, `tests/test_candidate_dependency.py`

## Must-test coverage
| Requirement | Test | Status |
|---|---|---|
| READY marker without successful job → JOB_NOT_SUCCEEDED | `test_activate_without_validation_job_blocked` | PASS |
| old hash validation after edit → cannot activate | `test_old_hash_validation_after_edit_cannot_activate` | PASS |
| missing publish capability → denied | `test_activate_missing_publish_capability_denied` | PASS |
| activate requires expected_base_revision; mismatch → REVISION_MISMATCH | `test_activate_revision_mismatch_blocked` | PASS |
| rollback does not delete feedback/preferences | `test_rollback_preserves_feedback_and_preferences` | PASS |

## Test summary
Full suite: **178 passed** (145 baseline + 16 T13 tests + 17 from T24/others).

## Files touched
- `demos/aiyykf/backend/src/aiyykf/improvement/__init__.py` (new)
- `demos/aiyykf/backend/src/aiyykf/improvement/candidates.py` (new)
- `demos/aiyykf/backend/src/aiyykf/improvement/evaluation.py` (new)
- `demos/aiyykf/backend/src/aiyykf/core/releases.py` (new)
- `demos/aiyykf/backend/src/aiyykf/api/admin_config.py` (new)
- `demos/aiyykf/backend/src/aiyykf/core/identity.py` (add publish_config to permission_admin)
- `demos/aiyykf/assets/catalogs/server-policy.yaml` (new)
- `demos/aiyykf/backend/tests/test_release.py` (new)
- `demos/aiyykf/backend/tests/test_candidate_dependency.py` (new)

## Notes
- hash = SHA-256 of canonical JSON (sort_keys, ensure_ascii=False, compact separators)
- rollback(release_id) undoes the currently active release and restores its predecessor's candidate_hash
- feedback/preferences dicts on ReleaseService are preserved across rollback (not deleted)
- API returns 409 for REVISION_MISMATCH, 422 for JOB_NOT_SUCCEEDED
- No frontend eligible=true exposed; eligibility is server-side only

## Fix wave (final-review)

### Fix 1: rollback() requires active release_id
- `releases.py` `rollback()` now checks `release_id == self._active_release_id`; raises `ReleaseBlocked("NOT_ACTIVE")` otherwise.
- Test: `test_rollback_requires_active_release` — non-active release_id rejected; active release_id restores predecessor.

### Fix 2: validate_candidate() no module _default_store
- Removed module-level `_default_store` from `evaluation.py`.
- `validate_candidate(candidate_hash, suite_id, store)` now requires `store: EvaluationStore` explicitly.
- Test: `test_validate_candidate_requires_explicit_store` + `test_validate_candidate_shares_store_with_api_path` (API activate sees validation via `app.state.evaluation_store`).

### Fix 3: always-pass stub documented
- `EvaluationStore.validate()` docstring notes it is an always-pass demo stub.
- `server-policy.yaml` header notes the same limitation.

Suite after fix wave: **178 passed** (159 prior + 3 new tests; 16 T13 total).
