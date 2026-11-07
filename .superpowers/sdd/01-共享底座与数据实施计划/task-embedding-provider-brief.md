# Brief embedding-provider — embedding 供应商接入

## Goal
Make OpenAI-compatible embeddings first-class; keep hash-v1 clearly fallback.

## Deliverables
1. `knowledge/embeddings.py` — factory `get_embedding_provider(profile_id=None)`:
   - `AIYYKF_EMBEDDING_*` → OpenAICompatibleEmbeddingProvider
   - else hash-v1 with production_quality=False
2. `scripts/probe-embeddings.ps1` — ping embed API if configured; write reports/environment embed section
3. Tests: factory selection, missing env stays hash-v1, result profile_id stamped
4. Update acceptance-matrix: embedding status honest

## Constraints
TDD; suite green (~343+). No git. No subagents.
Ledger `Task embedding-provider: complete (...)`
