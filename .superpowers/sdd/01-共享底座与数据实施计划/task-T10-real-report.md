# Task T10-real-report — embedding + rerank + E0–E3

## Status
complete — suite 135/135 (baseline 124 + 11 new)

## Delivered
1. `knowledge/embeddings.py`
   - `EmbeddingProvider` protocol (`profile_id`, `production_quality`, `embed`)
   - `HashEmbeddingProvider` profile `hash-v1`: deterministic stdlib feature-hash
     bag-of-tokens, L2-normalized, 128-dim. **Explicitly labeled
     `production_quality = False`** and documented as NOT production embedding
     quality (module `HASH_V1_NOTE`).
   - `OpenAICompatibleEmbeddingProvider`: POST `{base}/embeddings`, real HTTP.
   - Plug-in via env (no code change): `AIYYKF_EMBEDDING_BASE_URL`,
     `AIYYKF_EMBEDDING_API_KEY`, `AIYYKF_EMBEDDING_MODEL`, optional
     `AIYYKF_EMBEDDING_PROVIDER=hash` to force fallback.
   - **DeepSeek does NOT offer embeddings** — documented in module docstring;
     do not point `AIYYKF_EMBEDDING_*` at api.deepseek.com.
   - `cosine_similarity`: pure-Python, numpy-free.
2. `knowledge/rerank.py`
   - `RerankProvider` protocol (API/neural rerank plugs in later, same contract)
   - `LexicalOverlapReranker` profile `lex-overlap-v1`: unique-query-token
     coverage, stable on ties.
3. `knowledge/pipeline.py`
   - `RetrievalProfile` + presets `PROFILE_E0/E1/E2/E3`
   - `RetrievedChunk` carries `score`, `score_kind`, `mode`, `profile_id`,
     `embedding_profile`, `rerank_profile` on every hit
   - `hybrid_retrieve(query, chunks, profile) -> list[RetrievedChunk]`
     - E0 BM25 | E1 dense cosine | E2 RRF(BM25+dense) | E3 RRF+rerank
     - dense: Qdrant when caller passes an available `QdrantVectorStore`,
       else numpy-free Python cosine over embeddings
4. `tests/test_real_retrieval.py` — 11 tests (RED → GREEN)

## Score honesty (no fake scores)
- E0 scores == `BM25Index.search` scores exactly (asserted).
- E1 scores == `cosine_similarity(query_vec, chunk_vec)` exactly (asserted).
- E2 scores == real RRF `Σ 1/(60+rank)` over the two rankings (asserted).
- E3 scores == lexical coverage in [0,1]; rerank reorders E2 candidates.
- `hash-v1` is deterministic + labeled non-production; every result records
  profile id, e.g. `E3-rrf-rerank/hash-v1/lex-overlap-v1`.
- E0–E3 numbers must always be reported with their `profile_id`. This
  experiment is NOT claimed as production RAG.

## Tests
- `tests/test_real_retrieval.py`: 11/11 pass
  - E0 finds leave text (`POL-LEAVE-002`, 病假/请假) on reviewed corpus
  - E2 fuses (BM25-favored A + dense-favored B both present; exact RRF math)
  - E3 reorders (B moves to top via lexical overlap vs E2's A)
  - profiles labeled on every hit for all four modes
  - hash-v1 determinism + non-production flag; env plug-in selects
    OpenAI-compatible provider
- Full suite: **135 passed** (baseline 124 kept green)

## Concerns / limits
- `hash-v1` is a lexical stand-in only — dense E1/E2/E3 quality on hash-v1 is
  NOT comparable to real embedding models; switch via `AIYYKF_EMBEDDING_*`
  before any product claim.
- Qdrant dense path is exercised only when a store is passed and `available()`;
  current unit tests use the pure-Python cosine path (deterministic offline).
  Existing `test_qdrant_optional_roundtrip` still covers the store API.
- Lexical overlap reranker is a transparent baseline; API rerank is interface-
  ready (`RerankProvider`) but not implemented.
- E3 reranks the full fused candidate list (fine at corpus-demo scale).
