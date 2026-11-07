# Report: knowledge-ask — 制度 RAG 问句 API + 知识台

**Status**: complete
**Date**: 2026-10-17
**Suite**: 144 passed (baseline 135 + 9 new), 2 pre-existing warnings

## Deliverables

| # | Item | Status |
|---|------|--------|
| 1 | `knowledge/answer.py` — `answer_policy_question(question, corpus_dir, ctx)` | done |
| 2 | `api/knowledge.py` — `POST /api/knowledge/ask` CSRF + auth | done |
| 3 | Router wired in `main.create_app` | done |
| 4 | Frontend `KnowledgePage.tsx` + 两 tab（经营分析 / 制度咨询） | done |
| 5 | `tests/test_knowledge_ask_api.py` — stub-safe | done (9 tests) |

## Design notes

### answer_policy_question
- Loads `assets/reviewed-corpus` via existing `load_corpus`, chunks with `chunk_document`, retrieves via `hybrid_retrieve(..., PROFILE_E0)` (BM25 only — stub-safe, no model/embedding dependency).
- Returns `{answer, citations[], retrieved[], mode}`.
- **Citations**: deduplicated by `doc_id`, each `{doc_id, title, version, snippet, chunk_id}` — snippet is the most query-relevant line from the chunk (char-overlap scoring), capped at 120 chars.
- **No fabricated legal claims**: answer body is only attributed paraphrase of retrieved snippets plus a fixed disclaimer (「不构成法律意见」). Empty retrieval → `needs_clarification` with no invented content.
- **Personal-state questions** (`还剩/余额/我的年假/单号/…`) → `mode="needs_clarification"`; points caller to HR system, still surfaces rule snippets as口径参考. Never invents a personal balance.
- **ctx.doc_scopes filter**: if identity declares non-empty `doc_scopes` (and no `*`), only docs whose `read_scopes` intersect are visible. Demo `ops_east` has empty `doc_scopes` → full corpus (documented demo default).

### API
- `POST /api/knowledge/ask` body `{question}` — same CSRF (`X-CSRF-Token`) + session cookie pattern as `api/analysis.py`.
- Unauthenticated → 401; missing/invalid CSRF → 403; blank question → 400.
- Response: `{answer, citations, retrieved, mode, contains_sql: false}`. No SQL, no filesystem paths, no secrets. Audit action `knowledge.ask`.
- Corpus path: `app.state.corpus_dir` override (used by tests) else `demos/aiyykf/assets/reviewed-corpus` resolved from `__file__.parents[4]`.

### Frontend
- `src/features/knowledge/KnowledgePage.tsx`: login (demo `ops_east`), question input, ask, answer card with mode badge, 引用依据 cards (`title` + `doc_id` + `version` + `snippet`), 检索片段 table.
- `src/main.tsx`: sidebar two-tab switcher 经营分析 / 制度咨询 (Chinese UI).

## Tests (TDD)

`tests/test_knowledge_ask_api.py` — 9 tests, written RED first (ModuleNotFoundError), then GREEN:

1. `test_answer_leave_question_cites_leave_doc` — 「请病假连续两天需要什么材料？」 → citation `doc_id` startswith `POL-LEAVE`
2. `test_answer_personal_balance_clarifies` — 「我的年假还剩几天？」 → `needs_clarification`, no invented balance
3. `test_answer_never_embeds_sql_or_paths` — payload free of SQL / absolute paths
4. `test_answer_with_hr_scope_still_answers_leave` — ctx with `doc_scopes={"employee","hr"}` still cites leave
5. `test_knowledge_ask_leave_citation` — HTTP leave question → `POL-LEAVE` citation, `contains_sql=false`
6. `test_knowledge_ask_unauthenticated_rejected` — 401/403
7. `test_knowledge_ask_requires_csrf` — 401/403
8. `test_knowledge_ask_personal_question_clarifies` — HTTP personal question → `needs_clarification`
9. `test_knowledge_ask_empty_question_rejected` — 400/422

## Verification

```
cd demos/aiyykf/backend
& "D:\Program Files\AI\AIYYKF\demos\.venv\Scripts\python.exe" -m pytest tests/ -q
→ 144 passed, 2 warnings in 14.54s

cd demos/aiyykf/frontend
npm run build  → tsc -b && vite build ✓ (151.48 kB)
```

## Files

**Created**
- `demos/aiyykf/backend/src/aiyykf/knowledge/answer.py`
- `demos/aiyykf/backend/src/aiyykf/api/knowledge.py`
- `demos/aiyykf/backend/tests/test_knowledge_ask_api.py`
- `demos/aiyykf/frontend/src/features/knowledge/KnowledgePage.tsx`

**Modified**
- `demos/aiyykf/backend/src/aiyykf/main.py` (wire `build_knowledge_router`)
- `demos/aiyykf/frontend/src/main.tsx` (two-tab shell)

## Residual / deferred
- Retrieval mode is fixed E0-BM25 (stub-safe). E2/E3 hybrid + embedding plug-in is available in `pipeline.py` but not exposed on this endpoint yet.
- `ctx.doc_scopes` filter is soft: empty scopes = full corpus (matches demo seed). Real HR/manager scope matrix is a later task.
- No `GET /api/knowledge/sources/{content_hash}` source-viewer endpoint (out of this brief's scope).
- Answer composition is snippet-attribution, not LLM generation — intentional for 「no fabricated legal claims」 under stub-safe constraint.

## Fix round 1
- Fixed `api/analysis.py` default metrics-catalog path: `parents[3]` → `parents[4]` (was resolving to `backend/assets/...` which does not exist, so `load_catalog` silently fell back to `None` inside the try/except). Extracted `_default_catalog_path()` helper for testability. `tools.py` / `executor.py` / `query_spec.py` already used the correct `parents[4]`.
- Added `test_default_catalog_path_resolves_to_real_file` in `tests/test_analysis_ask_api.py` (path is a real file; `load_catalog` yields `M01`).
- Suite: 145 passed (was 144).
