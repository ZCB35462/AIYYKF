# Task I3I4 report — multi-fact group align + SQL guard

**Status**: DONE
**Date**: 2026-10-17
**Scope**: deferred Important findings I3, I4 from independent review (before T07 agent wiring)

## TDD sequence

1. Wrote 6 failing tests in `tests/test_review_fixes.py` → 6 failed (RED):
   - `test_i3_multi_fact_group_by_aligns_on_dim_keys` — duplicate dim keys `[EAST,WEST,EAST,WEST]`
   - `test_i3_derived_metrics_computed_after_alignment` — M03 per-row from partial fact row (`0 != 9000`)
   - `test_i3_dim_key_only_in_one_fact_family_still_emitted` — missing outer key (`None != 0`)
   - `test_i4_sql_guard_*` (3) — `ModuleNotFoundError: aiyykf.analysis.sql_guard`
2. Implemented `sql_guard.py` + executor alignment + guard hook.
3. Fixed two follow-on failures: sqlglot classifies `And`/`Or` as `Func` subclasses (whitelist by exact AST type, not `isinstance(Func)`); catalog-level M08 dims reject `region` so the "legitimate SQL" test compiles multi-fact via `ValidatedSpec` (same path as I3 tests).
4. GREEN: `tests/test_review_fixes.py` 12/12. Full suite `tests/` **79 passed** (was 73).

## I3 — multi-fact group_by rows align on dimensions

**File**: `src/aiyykf/analysis/executor.py` (`execute_queries`)

**Problem**: `flat_rows` concatenated every fact-family row; business-row rebuild keyed nothing. Two fact queries sharing `group_by` emitted N×M rows with partial metrics / duplicate dim keys. Derived metrics were computed from each fact row alone.

**Fix**:
- Collect `(CompiledQuery, rows)` per fact family.
- Outer-align on `tuple(row[dim] for dim in group_by)` into an ordered `aligned` map.
- Merge each query's metric aliases into the keyed slot via `_merge_metric_value` (C2 additive semantics).
- `event_count` summed across fact families for the same key.
- After alignment, derived metrics (M03/M06) evaluated on the **merged base values** in the slot.
- Missing metric for a key that exists in only one fact family → `0` (outer-align).

Totals path unchanged (still merges across all rows before derived-on-totals).

### Tests (all in `tests/test_review_fixes.py`)

| Test | Assertion |
|------|-----------|
| `test_i3_multi_fact_group_by_aligns_on_dim_keys` | cash M01 + inventory M08, `group_by=region` → exactly 2 rows; EAST `M01=10000,M08=10`; WEST `M01=20000,M08=0`; no duplicate dim keys |
| `test_i3_derived_metrics_computed_after_alignment` | M03+M08 → EAST `M03=9000` (10000−1000), WEST `M03=20000`; M08 still aligned |
| `test_i3_dim_key_only_in_one_fact_family_still_emitted` | delete WEST inventory rows → WEST row still emitted with `M01=20000,M08=0` (outer) |

Seed (`_seed_scoped_db`): cash EAST payment 10000 / WEST payment 20000 / EAST refund 1000; inv EAST receipt 10 / WEST fulfillment 3 (M08 receipt-qty 0).

Note: catalog M08 dims are `[supplier, sku, location]` (no `region`), so end-to-end `validate_spec(["M01","M08"], group_by=["region"])` is rejected at catalog grain. Tests compile via `ValidatedSpec` against the simplified fact schema where both `cash_events` and `inventory_events` expose `region_code` — same as production `compile_query` output shape.

## I4 — SQL parse + allowlist gate before execute

**New file**: `src/aiyykf/analysis/sql_guard.py`
**Hook**: `executor.execute_queries` — runs `guard_compiled()` for every query **after** `compile_query` returns and **before** `_open_readonly` / `conn.execute`. Raises `CompileError("SQL_GUARD", ...)`.

**Dependency**: `sqlglot` **30.24.0** installed into `demos/.venv` and pinned in `pyproject.toml` + `requirements.lock`. Parse-based gate chosen over a hand-rolled tokenizer.

### Allowlist rules (`guard_sql` / `guard_compiled`)

1. Exactly one statement (`sqlglot.parse`); root must be `Select` (optional `With`/`CTE`).
2. Reject comments in source text (`--`, `/*`, `*/`) — comment smuggling.
3. Reject `Union` anywhere in the tree.
4. AST node types restricted to compiler-emitted set + safe WITH scaffolding: Select/From/Where/Group/Order/Ordered/Limit/Alias/Identifier/Column/Literal/Placeholder/Table/TableAlias/With/CTE/Star/Distinct/And/Or/Not/EQ/NEQ/GT/GTE/LT/LTE/In/Neg/Null/Boolean/Paren/Sum/Count/Coalesce/Case/If.
5. `Anonymous` functions (e.g. `load_extension`) rejected; any other `Func` subclass not in the set rejected. **Gotcha**: sqlglot types `And`/`Or` as `Func` — whitelist by exact type, not `isinstance(node, exp.Func)`.
6. Tables: only `cash_events` / `inventory_events` (+ CTE aliases defined in the same statement).
7. Placeholders: only `:name` form (`?`, `$n`, `@n` rejected).
8. `Star` only under `Count` (`COUNT(*)`); bare `SELECT *` rejected.
9. `guard_compiled` additionally checks bound param names == placeholder names (both directions).

### Tests

| Test | Coverage |
|------|----------|
| `test_i4_sql_guard_rejects_malicious_sql` | ATTACH, PRAGMA, INSERT, UPDATE, DELETE, DROP, stacked `;`, `SELECT * FROM sqlite_master`, unknown table `users`, UNION, `load_extension`, `--` comment, `/* */` comment, comment+stacked, `?` placeholder |
| `test_i4_sql_guard_allows_compiled_queries` | `compile_query` output for cash-only and cash+inventory passes |
| `test_i4_guard_runs_between_compile_and_execute` | hand-built `CompiledQuery` with stacked SQL raises `CompileError("SQL_GUARD")` from `execute_queries`; table still intact (3 rows) — guard is before execute |

## Files changed

- `demos/aiyykf/backend/src/aiyykf/analysis/executor.py` — I3 alignment + I4 guard hook
- `demos/aiyykf/backend/src/aiyykf/analysis/sql_guard.py` — **new** (I4)
- `demos/aiyykf/backend/tests/test_review_fixes.py` — 6 new tests (I3×3, I4×3)
- `demos/aiyykf/backend/pyproject.toml` — `sqlglot>=30,<31`
- `demos/aiyykf/backend/requirements.lock` — `sqlglot==30.24.0`

## Verification

```
cd demos/aiyykf/backend
& "D:\Program Files\AI\AIYYKF\demos\.venv\Scripts\python.exe" -m pytest tests/ -q
→ 79 passed, 1 warning in ~10s
```

Oracle facts untouched: toy cash M01/M02/M03 = 30000/10000/20000 cents still green.

## Concerns / residuals

- I3 tests compile via `ValidatedSpec` because catalog dims for M08 omit `region`; a future richer schema (or catalog dim expansion) would let `query_metrics` hit the same path end-to-end. The executor alignment itself is schema-agnostic.
- `sqlglot` is a new runtime dep; version pinned to 30.24.0. If the demo image bakes deps from `requirements.lock`, rebuild/refresh is needed.
- Guard allowlist is intentionally strict (no `*`, no comments, no non-`:name` params). Compiler output fits; any future SQL template change must extend `_ALLOWED_NODE_TYPES`.
- I5 (progress-handler timeout) remains deferred.

---

## Round 1 review fix — I-1 (Important) + M-1

**Status**: DONE

### I-1: caller-supplied `allowed_tables` must not expand the security allowlist

**Problem**: `guard_sql`/`guard_compiled` used `frozenset(allowed_tables)` as-is when provided. A hand-built `CompiledQuery(allowed_tables=("sqlite_master",))` passed the table check and could reach sqlite execute.

**Fix** (`src/aiyykf/analysis/sql_guard.py`): always intersect caller list with `DEFAULT_ALLOWED_TABLES`:
`tables_ok = DEFAULT_ALLOWED_TABLES & frozenset(allowed_tables)` (None → DEFAULT). Caller list can only narrow, never expand.

### M-1: reject schema/catalog-qualified table names

**Fix**: reject `exp.Table` nodes when `args["db"]` or `args["catalog"]` is set (`main.cash_events`, `evil.cash_events`, `temp.…`). Bare allowlist names only.

### TDD

RED first:
- `test_guard_rejects_expanded_allowed_tables` — DID NOT RAISE (sqlite_master via lying `allowed_tables`)
- `test_guard_rejects_schema_qualified_tables` — DID NOT RAISE (`main.cash_events`)

GREEN after fix. Full suite `tests/` **81 passed** (was 79; +2 new).
