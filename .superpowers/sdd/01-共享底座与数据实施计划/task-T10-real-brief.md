# Brief T10-real-retrieval — embedding + rerank + E0–E3

## Context
AIYYKF knowledge pipeline. BM25+RRF+splitters+optional Qdrant already exist under demos/aiyykf/backend/src/aiyykf/knowledge/. Need REAL embedding profile + rerank + fusion experiments.

## Deliverables
1. `knowledge/embeddings.py` — EmbeddingProvider protocol; OpenAI-compatible HTTP (DeepSeek does NOT do embeddings — use local hash-based deterministic embedding fallback profile labeled `hash-v1`, and document that real API embeddings can plug in via env `AIYYKF_EMBEDDING_*`). Must NOT pretend hash is production embedding quality.
2. `knowledge/rerank.py` — simple lexical overlap reranker + interface for API rerank later.
3. `knowledge/pipeline.py` — `hybrid_retrieve(query, chunks, profile) -> list[RetrievedChunk]` with modes E0 BM25, E1 dense, E2 RRF, E3 RRF+rerank.
4. `tests/test_real_retrieval.py` — TDD: E0 finds leave text; E2 fuses; E3 reorders; profiles labeled in results; no fake scores.

## Constraints
- TDD; full suite must stay green (currently ~124)
- Qdrant if available use for dense; else numpy-free Python cosine on embeddings
- Do not claim E0-E3 "passed as production RAG" without recording profile id
- No git. No subagents.

## Report
Write to D:\Program Files\AI\AIYYKF\.superpowers\sdd\01-共享底座与数据实施计划\task-T10-real-report.md
Return: status, files, test line, concerns.
Append ledger: `Task T10-real: complete (...)`
