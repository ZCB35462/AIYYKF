# Brief knowledge-ask — 制度 RAG 问句 API + 知识台

## Context
AIYYKF: analysis chat already has POST /api/analysis/ask. Knowledge workspace needs analogous ask with citations from corpus chunks.

## Deliverables
1. `knowledge/answer.py` — `answer_policy_question(question, corpus_dir, ctx) -> {answer, citations[], retrieved[], mode}` using BM25/hybrid_retrieve; no fabricated legal claims; missing info → clarify.
2. `api/knowledge.py` — `POST /api/knowledge/ask` with CSRF + auth; response no SQL, no secrets.
3. Wire router in main.create_app.
4. Frontend `src/features/knowledge/KnowledgePage.tsx` + tab in main.tsx (simple two-tab: 经营分析 / 制度咨询).
5. `tests/test_knowledge_ask_api.py` — stub-safe; leave question returns leave-related citation doc_id; unauthenticated 401/403.

## Constraints
- Chinese UI; citations must include doc_id + snippet
- Use existing load_corpus on assets/reviewed-corpus
- TDD; suite green
- No git. No subagents.

## Report
D:\Program Files\AI\AIYYKF\.superpowers\sdd\01-共享底座与数据实施计划\task-knowledge-ask-report.md
Append ledger: `Task knowledge-ask: complete (...)`
