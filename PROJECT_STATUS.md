# WebMind AI 2.0 — Project Status

**Last Updated:** 2026-12-23  
**Current Milestone:** M4 — Hybrid Retrieval & Grounded RAG (`VERIFIED — M4.6 PDF INGESTION VERIFIED`)  
**Milestone Status:** M1 `VERIFIED` | M2 `VERIFIED` | M2 DB Audit `COMPLETED` | M3 `VERIFIED` | M4.1 `VERIFIED` | M4.2 `VERIFIED` | M4.3 `VERIFIED` | M4.4 `VERIFIED` | M4.5 `VERIFIED` | M4.6 `VERIFIED` | M5 `PLANNED`

## 1. Repository Audit Summary & Canonical Identity

- **Branch:** `main` (tracking `origin/main` at `https://github.com/prathham-k21/webmind-ai.git`)
- **Latest Commit:** `f556781` parent (`main`; M4.1–M4.6 committed onto `main`)
- **Existing v1 Codebase:** Intact (`app.py`, `src/`), compiling cleanly (`python -m py_compile` exit `0`).

## 2. Capability Matrix (Separated by Verification State)

### Existing v1 Capabilities (Preserved)

- Streamlit single-page RAG UI (`app.py`), static scraping (`src/scraper.py`), word chunking (`src/chunker.py`), in-memory Qdrant (`src/vector_db.py`), Gemini engine (`src/engine.py`), URL/token helpers (`src/utils.py`).

### Verified in M1 & M2

- FastAPI modular monolith (`backend/app/`) with local-first `LLMProvider` (`OllamaProvider` verified on `llama3.2:latest`, `8/8` workloads + streaming; zero mandatory paid API keys).
- M2 domain (`users`, `workspaces`, `workspace_members`, `projects`, `data_sources`, `documents`), Argon2id + JWT auth, role-based tenant isolation, and persistent `QdrantStore` (M2 DB audit completed).

### Verified Live in M3

- **PostgreSQL `0003_m3_ingestion_pipeline` & Constraints:** Confirmed `alembic current` and `alembic heads` at `0003_m3_ingestion_pipeline (head)`. Verified all 12 tables (`users`, `workspaces`, `workspace_members`, `projects`, `data_sources`, `documents`, `crawl_jobs`, `document_versions`, `document_chunks`, `vector_cleanup_outbox`, `system_probes`, `alembic_version`), 33 constraints (including deferrable composite `fk_documents_active_version_same_doc`, `uq_document_versions_id_document_id`, `uq_data_sources_project_url_hash`, `uq_documents_project_url_hash`), and 50 indexes while preserving M2 development data.
- **Celery + Redis + Worker Recovery:** Independent `webmind-worker` container (`celery@86306955b9f7`) connected to Redis (`PONG`), registering 4 tasks, disposing inherited SQLAlchemy pools on `ForkPoolWorker` init, reclaiming stale `PROCESSING` outbox events (`OUTBOX_PROCESSING_TIMEOUT_SECONDS=300`), and finalizing stuck `INDEXING` crawl jobs (`reconcile_stuck_indexing_jobs()`).
- **SSRF-Hardened Crawler + Playwright (`backend/app/ingestion/`):** Verified live API SSRF blocking (`422` for `127.0.0.1`, `localhost`, `169.254.169.254`, `10.0.0.1` with default `CRAWL_ALLOW_PRIVATE_NETWORKS=false`). Verified controlled local site domain crawl (`/` + `/about` via sitemap + `/docs` + `/spa` via headless Chromium `PlaywrightBrowserFetcher`), `robots.txt` blocking, and external link exclusion.
- **MinIO Object Storage, Versioning & Outbox Cleanup:** `cgr.dev/chainguard/minio:latest` + `minio-init` created `webmind-raw-snapshots`. Verified unchanged content deduplication (`[1]` version kept), changed content versioning (`[2, 1]` snapshots kept in MinIO while `cleanup_outbox_event_id` triggers immediate Qdrant deletion of stale v1 vectors), and source deletion removing PostgreSQL + Qdrant + MinIO objects cleanly.
- **Real Local Embeddings & Persistent Qdrant:** Verified on migrated `E:` Docker storage (`E:\DockerData\DockerDesktopWSL`): `sentence-transformers/all-MiniLM-L6-v2` (`device=cpu`, `dim=384`, `6.538s` load, `0.061s` first batch=32, `0.037s` warm batch=32, `966.48 MB` peak `VmHWM`) and live Qdrant cosine retrieval with strict workspace isolation.
- **Live Integration, Restart Persistence & Regressions:** **63/63** `pytest` passed inside Docker against live PostgreSQL (`webmind_test`) + live Qdrant (`http://qdrant:6333`); **62 passed, 1 skipped** on host SQLite; frontend `tsc --noEmit`, Vitest (**2/2**), `vite build`, and live `http://localhost:5173` (`HTTP 200`) passed; all data survived storage migration (`C:` -> `E:`) and `docker compose restart postgres redis qdrant minio backend worker frontend`.

### Verified in M4.1 (Retrieval Foundation)

- **Alembic `0004_m4_hybrid_retrieval`:** Cross-dialect index `ix_documents_ws_active_version` on `documents (workspace_id, active_version_id)`, plus PostgreSQL-only `GENERATED ALWAYS AS (to_tsvector('simple', regexp_replace(regexp_replace(lower(text), '[^a-z0-9]+', ' ', 'g'), '([a-z0-9]{128}[a-z0-9]{128})[a-z0-9]+', '\1', 'g'))) STORED` column `search_vector` and GIN index `ix_document_chunks_search_vector` on `document_chunks`. Verified upgrade from `0003` preserving existing chunk data and clean downgrade to `base`.
- **Shared Retrieval Contracts & Active-Version Hydration (`backend/app/retrieval/`):** `RetrievalScope`, `RetrievedPassage`, `SparseCorpusStats`, `BaseRetriever`, `validate_retrieval_scope()`, and `hydrate_active_chunks()` enforcing mandatory `workspace_id`, `Document.active_version_id == DocumentChunk.document_version_id`, and cross-workspace `project_id`/`source_ids` rejection (`403`/`404`).
- **Dense Retriever & Source Filtering (`backend/app/retrieval/dense.py`, `backend/app/vector_store/qdrant_store.py`):** Extended `QdrantStore.search()` with `MatchAny` `source_ids` filtering and explicit empty-list short-circuit; verified `DenseRetriever` ordering, workspace/project/source isolation, stale `v1` exclusion, and live 384-dim `sentence-transformers/all-MiniLM-L6-v2` + Qdrant `v1.13.4` smoke retrieval.
- **Corpus-Wide Sparse BM25 Retriever (`backend/app/retrieval/sparse.py`):** Implemented exact corpus-wide `(N, avgdl, df(t))` BM25 (Lucene IDF variant) over the full active retrieval scope with 100% PostgreSQL/Python tokenizer and `avgdl` parity across empty, punctuation, underscore, non-ASCII, and >256-char tokens (`71/71` passed in Docker live PostgreSQL + Qdrant + MiniLM; `68 passed, 3 skipped` on host; 1k/10k/20k BM25 baseline measured in PostgreSQL).

### Verified in M4.3 (Optional Local Cross-Encoder Reranking)

- **Reranker Abstraction & Local Implementation (`backend/app/retrieval/reranker.py`):** Implemented `RerankerProvider`, `LocalCrossEncoderReranker` (`cross-encoder/ms-marco-MiniLM-L-6-v2` via Sentence Transformers), thread-safe lazy singleton cache `_RERANKER_CACHE`, CPU fallback when CUDA unavailable, and validated settings (`RERANKER_ENABLED=false` by default under the lean retrieval policy, `RERANKER_DEVICE`, `RERANKER_BATCH_SIZE=16`, `RERANKER_TOP_K=5`, `RERANKER_FALLBACK_ON_ERROR=true`). Zero startup weight downloads; zero paid API keys.
- **Hybrid Pipeline Integration & Failure Policy (`backend/app/retrieval/hybrid.py`, `types.py`):** Extended `HybridRetriever` with optional bounded reranking (`RETRIEVAL_RERANK_CANDIDATE_LIMIT`, strictly post active-version DB hydration), `use_reranker` bypass without loading weights, transparent `fallback_rrf` failure diagnostics (`reranker_error`, `reranker_status`), equal-score tie-breaking via original `rrf_score`, and preservation of all RRF/dense/sparse metadata (`rrf_score` never overwritten by `rerank_score`).
- **Verification & Benchmark Evidence:** Verified **83/83** live Docker tests (PostgreSQL 16 + Qdrant `v1.13.4` + `all-MiniLM-L6-v2` + `cross-encoder/ms-marco-MiniLM-L-6-v2`), **79 passed, 4 skipped** on host SQLite, Cross-Encoder pool timings (`cpu`, `batch=16`, `7.72s` cold load; warm med `29.13ms` @5, `51.49ms` @10, `109.68ms` @20), and honest 4-way IR benchmark comparison (`hybrid_rrf` `NDCG@10=1.0000`, `hybrid_rrf_ce` `NDCG@10=0.9651` — confirming Hybrid Dense + BM25 + RRF as the default retrieval strategy).

### Verified in M4.4 (Grounded RAG Generation & Citations)

- **Citation & Grounding Validator (`backend/app/rag/citations.py`):** Implemented `CitationItem` (1-based IDs mapped strictly to retrieved passage metadata), `build_citations_from_passages()`, and `validate_citations()` separating identifier validity (`valid_citation_ids`, `invalid_citation_ids`, `sanitized_answer` stripping fabricated `[k]` tags without remapping), heuristic claim coverage (`citation_coverage`), and heuristic lexical overlap diagnostics (`mean_lexical_overlap`, explicitly documented as non-entailment heuristic that never discards valid low-overlap citations).
- **Grounded RAG Service (`backend/app/rag/service.py`, `config.py`, `.env.example`):** Implemented `GroundedRAGService(hybrid_retriever, llm_provider, settings)` exposing `answer()` and `answer_stream()` wired directly to `HybridRetriever.retrieve_with_trace()` and `LLMProvider` (`OllamaProvider` default, zero paid API keys). Includes XML-delimited untrusted-data prompt escaping, deterministic empty-retrieval refusal without invoking the LLM, optional `RAG_MIN_TOP_RRF_SCORE` (`None` by default), bounded `RAG_MAX_CONTEXT_PASSAGES` (`5`) & `RAG_MAX_CONTEXT_CHARS` (`6000`), and deferred terminal citation validation on streaming completion (`citations_validated=True` only on `final` event).
- **Verification Evidence:** Verified **89 passed, 1 skipped** inside Docker (`webmind_test` Postgres + Qdrant + MiniLM + opt-in Cross-Encoder), **85 passed, 5 skipped** on host SQLite (`34.88s`), **1/1** live Ollama `llama3.2:latest` grounded RAG smoke test (`11.50s`), frontend (`tsc --noEmit`, Vitest `2/2`, `vite build`), and legacy v1 `py_compile`.

### Verified in M4.5 (Ask API & Lightweight Follow-Up Conversations)

- **Lightweight Conversation Persistence (`backend/app/models/conversation.py`, `alembic/versions/0005_m4_conversations.py`):** Added `ResearchConversation` (`user_id`, `workspace_id`, `project_id`, `user_turn_count`) and `ResearchMessage` (`turn_number`, `role`, `content`, `insufficient_evidence`, `uq_research_messages_conv_turn_role`), keeping server-side 4-user-turn limits (`ASK_MAX_USER_TURNS=4`) and tenant/owner boundaries enforceable in PostgreSQL.
- **Grounded Follow-Up Context (`backend/app/rag/service.py`):** Extended `GroundedRAGService.answer()` and `answer_stream()` with optional `conversation_history` formatted inside bounded `<conversation_context>` (`RAG_MAX_HISTORY_CHARS=1600`, stripping old `[k]` markers) explicitly treated as non-authoritative clarification only while re-querying indexed knowledge fresh on every turn.
- **Ask & SSE Streaming Endpoints (`backend/app/api/routes/ask.py`, `schemas/ask.py`, `deps.py`, `main.py`):** Exposed `POST /api/v1/ask` and `POST /api/v1/ask/stream` (`text/event-stream` emitting `start`, `chunk`, `final`, `error`), enforcing JWT auth, workspace membership, project/source scope, conversation ownership/scope, and `409 conversation_turn_limit_reached` BEFORE opening SSE streams or generating responses, persisting completed turns atomically.
- **Verification Evidence:** Verified **94 passed, 1 skipped** inside Docker (`webmind_test` Postgres + Qdrant + MiniLM + opt-in Cross-Encoder), host `pytest` suite, Alembic single head `0005_m4_conversations (head)`, OpenAPI docs coverage, frontend `tsc`/`vitest`/`build`, and legacy v1 `py_compile`.

### Verified in M4.6 (PDF Discovery, Bounded SSRF-Safe Download & Text Extraction)

- **Configuration & Extractor (`backend/app/core/config.py`, `.env.example`, `backend/requirements.txt`, `backend/app/ingestion/pdf_extractor.py`):** Added validated `PDF_*` limits (`PDF_DOWNLOAD_ENABLED=true`, `PDF_MAX_DOWNLOAD_BYTES=20971520`, `PDF_DOWNLOAD_TIMEOUT_SECONDS=30.0`, `PDF_MAX_PAGES=200`, `PDF_MAX_EXTRACTED_CHARS=2000000`, `PDF_MAX_PER_CRAWL=20`), `pypdf>=5.0.0,<7.0.0`, `%PDF-` signature validation, disguised HTML detection (`pdf_disguised_html`), password-protected (`pdf_encrypted`), corrupted (`pdf_corrupted`), and zero-text scanned PDF refusal (`pdf_scanned_no_text`) without OCR infrastructure.
- **Crawler, Chunker, Snapshot & Outbox Integration (`backend/app/ingestion/crawler_policy.py`, `scraper.py`, `crawler.py`, `parser.py`, `chunker.py`, `services/ingestion_service.py`, `workers/crawl_tasks.py`):** Extended HTML link discovery and static fetcher for `.pdf` paths, query-param URLs returning `application/pdf`, SSRF redirect checks, streaming byte caps, Playwright-bypass for binary PDFs, page-aware `ParsedSection.page_number` chunking (`DocumentChunk.chunk_metadata`), MinIO `.pdf` archival, unchanged deduplication, v2 versioning, and full PostgreSQL/Qdrant/MinIO cleanup on deletion with zero database migration required (`0005_m4_conversations` remains head).
- **PDF Citation Page Metadata (`backend/app/rag/citations.py`, `rag/service.py`, `schemas/ask.py`, `api/routes/ask.py`):** Propagated optional `page_number` / `page_numbers` from retrieved PDF chunk metadata into `<evidence>` blocks and `CitationResponse` cleanly while keeping HTML citations (`None` / `[]`) backward compatible.
- **Verification Evidence (`backend/tests/test_pdf_ingestion.py`):** Verified **101 passed, 1 skipped** inside Docker against live PostgreSQL (`webmind_test`), live Qdrant (`v1.13.4`), real `all-MiniLM-L6-v2`, and real `cross-encoder/ms-marco-MiniLM-L-6-v2` (including live `execute_crawl_job` + `HybridRetriever` PDF page-number retrieval); **96 passed, 6 skipped** on host SQLite (`37.65s`); `alembic heads` (`0005_m4_conversations`); frontend `tsc`/`vitest`/`build`; and legacy v1 `py_compile`.

### Planned (Lean Product Roadmap: M5–M6)

- **M5:** Complete React research interface (URL crawl -> Ask Q&A -> citations -> structured research report -> PDF export).
- **M6:** End-to-end testing, bug fixing, documentation, and portfolio readiness.
- M5: Grounded conversational research & streaming via `LLMProvider`.
- M6: LangGraph multi-source agentic research, contradiction detection, evidence verification.
- M7: Research reports, exports, Ragas + multi-model local benchmark suite.
- M8: Security hardening (including non-root Celery/backend user & SSRF egress proxy), OpenTelemetry, CI/CD, v1 retirement readiness.
