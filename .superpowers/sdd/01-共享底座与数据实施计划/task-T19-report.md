# Task T19 Report — 反馈、个人偏好、可验证共享修复

## Status
DONE

## Deliverables
1. `improvement/feedback.py` — `FeedbackService` (`submit_feedback` / `review_feedback` / `link_fix` / `link_code_fix` / `record_accepted_fix` / `mark_corrected_this_round` / `mark_published`), `FeedbackView`, `RootCause`, `FeedbackStatus`, `AcceptedFix`
2. `improvement/preferences.py` — `PreferenceService` (`set_preference` / `get_preference` / `list_mine` / `delete_preference` / `record_explicit_condition` / `effective_scope`), `ALLOWED_PREFERENCE_KEYS`, `PreferenceView`
3. `api/feedback.py` — POST `/api/feedback`, GET `/api/feedback/mine`, GET `/api/feedback/{id}`, POST `/api/feedback/{id}/review`, POST `/api/feedback/{id}/link-fix`, GET/POST/DELETE `/api/preferences`
4. `main.py` — wire `build_feedback_router` + `app.state.feedback_service` / `preference_service`
5. `tests/test_feedback.py`, `tests/test_preferences.py`, `tests/test_correction_release.py`

## Must-test coverage
| Requirement | Test | Status |
|---|---|---|
| Feedback does not mutate shared metric catalog | `test_feedback_does_not_mutate_shared_metric` | PASS |
| Personal prefs cannot change shared formulas | `test_personal_prefs_cannot_change_shared_formulas` | PASS |
| Feedback read scope not auto-granted | `test_feedback_read_scope_not_auto_granted` | PASS |

## Interfaces (plan 01 T19)
- `submit_feedback(identity, result_id, target, comment) -> FeedbackView`
- `review_feedback(identity, feedback_id, classification, evidence_refs) -> FeedbackView`
- `set_preference(identity, key, value, expected_revision) -> PreferenceView`
- `link_fix(feedback_id, candidate_hash, validation_ids) -> FeedbackView`

## Four-path handling
| Path | Implementation | Status marker |
|---|---|---|
| 当轮理解错误改条件并重查 | `mark_corrected_this_round` | `corrected_this_round`（不自动发布） |
| 显式白名单个人显示/授权默认范围 | `PreferenceService` whitelist `amount_display_unit` / `chart_type` / `default_filter_scope` | 只存本人 |
| 共享事实走核验资产候选 | `link_fix(candidate_hash, validation_ids)` | `shared_pending` → T13 activate 后 `published` |
| 代码缺陷关联版本、不在线执行代码 | `link_code_fix(fix_version, ...)` | `generated_code` 恒为 None |

## Root cause taxonomy
`understanding` / `metric_calculation` / `data` / `retrieval` / `source_applicability` / `generation` / `cache_state` / `permission`

## Accepted-fix evidence quartet
`record_accepted_fix` requires `original_example` + `rewrite` + `adjacent_counterexample` + `baseline` (raises `ValueError` if any missing).

## Test summary
- T19 new tests: **42 passed** (`test_feedback.py` 25, `test_preferences.py` 11, `test_correction_release.py` 6)
- Full suite: **300 passed** (258 baseline + 42 T19)

## Files touched
- `demos/aiyykf/backend/src/aiyykf/improvement/feedback.py` (new)
- `demos/aiyykf/backend/src/aiyykf/improvement/preferences.py` (new)
- `demos/aiyykf/backend/src/aiyykf/api/feedback.py` (new)
- `demos/aiyykf/backend/src/aiyykf/main.py` (wire feedback router + app.state)
- `demos/aiyykf/backend/tests/test_feedback.py` (new)
- `demos/aiyykf/backend/tests/test_preferences.py` (new)
- `demos/aiyykf/backend/tests/test_correction_release.py` (new)

## Notes
- `active_catalog_hash()` is SHA-256 of `assets/catalogs/metrics-v1.yaml` bytes; `submit_feedback` / `review_feedback` / `link_fix` never touch it (asserted).
- `set_preference` rejects any key outside `{amount_display_unit, chart_type, default_filter_scope}` — formula-like keys (`metric_formula`, `formula`, `catalog`, …) always `UnknownPreferenceKey`.
- `expected_revision` is per-user optimistic concurrency; mismatch → 409 `REVISION_MISMATCH`.
- Deleting a pref does not destroy `record_explicit_condition` history; turn-explicit conditions win in `effective_scope`.
- Feedback read: submitter + `review_feedback` capability only. Review/transfer does **not** widen `visible_scope`.
- `mark_published` requires a linked `candidate_hash`; otherwise `ValueError`. Publish is gated on T13 `ReleaseService.activate` in `test_correction_release.py`.
- HTTP API follows `api/analysis.py` auth/CSRF: session cookie + `X-CSRF-Token` `secrets.compare_digest`; 401 `UNAUTHORIZED` / 403 `CSRF_FAILED`|`ACCESS_DENIED`.
- Environment note: `langgraph` was missing in this venv and was installed to restore the 258-test baseline (pre-existing `test_analysis_graph.py` / `test_analysis_resume.py` / `test_analysis_ask_api.py` collection dependency).

## Scenario record (原错→修复→发布→新会话同义问→相邻反例)
`test_original_error_fix_publish_then_new_session_and_counterexample` covers:
1. 原错 — `submit_feedback(ops, "res-original-error", "M03", "以后都加100元")`
2. 根因 — `review_feedback(..., RootCause.METRIC_CALCULATION, ...)`
3. 采纳修复 — `record_accepted_fix` with 原例/改写/相邻反例/基线
4. 候选+验证+T13 发布 — `link_fix` → `eval_store.validate` → `release_service.activate` → `mark_published`
5. 新会话同义问 — fresh `get_feedback` sees `PUBLISHED` + candidate_hash
6. 相邻反例 — `adjacent_counterexample` retained on fix for regression
