# ADR-003: Hybrid RAG and Citation Architecture

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

WebMind AI v1 performs dense-only vector search (`all-MiniLM-L6-v2`, `limit=5`) and joins retrieved chunks into a plain prompt, appending only deduplicated source URLs at the bottom of the response. This fails on exact keyword/identifier queries and lacks passage-level traceability.

## Decision

Target a multi-stage Hybrid RAG pipeline (implemented in M4–M5):
1. **Dense Retrieval:** Qdrant cosine similarity using Sentence Transformers embeddings.
2. **Sparse Retrieval:** BM25 lexical scoring over workspace chunks.
3. **Fusion:** Reciprocal Rank Fusion (RRF) combining dense and sparse candidate lists.
4. **Reranking:** Cross-Encoder scoring to select the highest-precision passages.
5. **Passage-Level Citations:** Persist chunk offsets, source URLs, and passage IDs so generated claims map directly to verifiable excerpts.

## Rationale

- Dense + BM25 + RRF improves recall across both conceptual queries and exact technical terms/acronyms.
- Cross-Encoder reranking substantially increases precision in the final LLM context window.
- Passage-level citations enable grounded answers and downstream contradiction verification.

## Consequences

- Increases ingestion and query complexity compared to v1; mitigated by keeping M1–M3 focused on persistence and async ingestion before introducing hybrid ranking in M4.
- Cross-Encoder models add compute latency at query time; candidate pool sizes must be bounded and profiled.
