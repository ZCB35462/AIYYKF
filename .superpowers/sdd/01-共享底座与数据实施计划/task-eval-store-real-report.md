# Task eval-store-real report — EvaluationStore 真校验

## Status
complete

## What shipped
`EvaluationStore.validate()` is no longer an always-pass stub. It runs three real gates over evidence recorded on the store:

1. **required asset hashes match candidate** — `require_assets({name: hash})` declares required assets; `bind_assets(candidate_hash, {name: hash})` records what the candidate carries. Any missing/mismatched required asset → `fail` / `asset_hash_mismatch`.
2. **suite_id registered and suite_hash matches** — `register_suite(suite_id, suite_hash)` registers the eval suite content hash; `record_report(EvalReport)` stores run evidence. Suite unknown → `fail` / `suite_not_registered`. Report suite_hash ≠ registered hash → `fail` / `suite_hash_mismatch` (blocks score reuse across suite versions).
3. **at least one case executed; fail if all skipped** — no report or `report.n_run == 0` → `fail` / `no_case_executed`. Skipped ≠ pass (T17 rule).

`gate_result: pass | fail | incomplete`
- `pass` — all gates clean and `n_pass == n_total` → `job_state="succeeded"`
- `fail` — integrity mismatch, zero executed, or executed cases wrong/refused → `job_state="failed"`
- `incomplete` — partial execution (skips/errors) with no hard case failures → `job_state="failed"`

`ValidationView` fields unchanged: `candidate_hash`, `suite_id`, `gate_result`, `job_id`, `job_state`, `safe_error`. Only the `gate_result` Literal widened `["pass","fail"] → ["pass","fail","incomplete"]` (required by the deliverable). `has_passing()` still requires `pass` + `succeeded`.

## Files
- `backend/src/aiyykf/improvement/evaluation.py` — real gates, `register_suite` / `require_assets` / `bind_assets` / `record_report`
- `backend/tests/test_eval_store_real.py` — 14 new tests (pass path, fail: suite missing / zero executed / asset hash mismatch / suite_hash mismatch / wrong answers, incomplete: partial skip + error, compat fields, delegate)
- `backend/tests/conftest.py` — `seed_validation` fixture (registers suite + passing EvalReport; does not stub validate())
- `backend/tests/test_candidate_dependency.py`, `test_release.py`, `test_correction_release.py`, `test_admin_config_api.py` — always-pass assumptions replaced with real evidence seeding
- `assets/catalogs/server-policy.yaml` — stub note replaced with real-gate note

## Test line
```
314 passed, 2 warnings in 24.86s   (baseline 300 + 14 new)
```

## TDD
1. `tests/test_eval_store_real.py` written first → 14/14 RED (missing register_suite/require_assets/… + gate_result Literal)
2. `evaluation.py` real gates → 14/14 GREEN; 12 legacy tests RED (they assumed always-pass)
3. Legacy tests seeded with real suite+report evidence → suite 314/314 GREEN

## Fail-path coverage (brief)
| Brief fail path | Test | gate_result |
|---|---|---|
| suite missing | `test_fail_when_suite_missing` | fail / suite_not_registered |
| zero executed | `test_fail_when_zero_executed_all_skipped`, `test_fail_when_no_report_recorded` | fail / no_case_executed |
| hash mismatch | `test_fail_when_required_asset_hash_mismatch`, `test_fail_when_required_asset_missing_from_candidate`, `test_fail_when_suite_hash_mismatch` | fail / asset_hash_mismatch, suite_hash_mismatch |
| always-pass stub replaced | `test_pass_when_suite_registered_assets_match_and_cases_executed` + legacy tests now seed real evidence | pass only with real evidence |

## Constraints honoured
- TDD; suite green (314/314)
- No git, no subagents
- ValidationView field names unchanged

## Notes / not claimed
- Evidence model (register_suite / record_report / bind_assets) is the in-memory store API; no on-disk suite registry yet — eval/*.json suites are loaded by evaluation_runner helpers, not auto-registered
- `incomplete` maps to `job_state="failed"` (sync validate() has no live "running" job); the `running` Literal value remains for future async validation jobs
- Empty required-asset set → asset gate vacuously passes (tests that don't care about assets skip require_assets)
