# Brief T19-feedback — 反馈、个人偏好、可验证共享修复

## Plan 01 T19 Interfaces
- `submit_feedback(identity, result_id, target, comment) -> FeedbackView`
- `review_feedback(...) -> FeedbackView`
- `set_preference(identity, key, value, expected_revision) -> PreferenceView`
- `link_fix(feedback_id, candidate_hash, validation_ids) -> FeedbackView`

## Must-test
- Feedback does not mutate shared metric catalog
- Personal prefs cannot change shared formulas
- Feedback read scope not auto-granted

## Deliverables
improvement/{feedback,preferences}.py, api/feedback.py, tests test_feedback/test_preferences/test_correction_release.py

## Constraints
TDD; suite green; no git; no subagents.
Report task-T19-report.md. Ledger `Task T19: complete (...)`
