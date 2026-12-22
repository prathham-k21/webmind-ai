# Handover History

## Session 11 — M4.6 PDF Discovery, Bounded SSRF-Safe Download & Text Extraction (2026-12-23)
- **Baseline Commit:** `f556781` (`main`, uncommitted M4.1–M4.6 changes).
- **Summary:**
  - Added `pypdf>=5.0.0,<7.0.0` (`backend/requirements.txt`), validated `PDF_*` settings (`config.py`, `.env.example`), and created `backend/app/ingestion/pdf_extractor.py` enforcing `%PDF-` signature validation, HTML-disguised-as-PDF rejection, encrypted/corrupted handling, scanned/image-only detection (`pdf_scanned_no_text`), and page-numbered `ParsedPage` extraction within page/char caps.
  - Integrated PDF discovery, MIME/extension checks, streaming size/timeout limits, `ParsedSection.page_number` chunking (`DocumentChunk.chunk_metadata`), MinIO `.pdf` archival, and deletion cleanup across the existing M3/M4 pipeline with zero schema migration (`0005_m4_conversations`), and exposed `page_number`/`page_numbers` on `CitationItem` and Ask `CitationResponse`.
  - Added `backend/tests/test_pdf_ingestion.py` and verified **101 passed, 1 skipped** inside Docker (`webmind_test` Postgres + Qdrant + MiniLM + opt-in Cross-Encoder), **96 passed, 6 skipped** on host SQLite (`37.65s`), `alembic heads` (`0005_m4_conversations`), frontend `tsc`/`vitest`/`build`, and legacy v1 `py_compile`.
  - **Final M4.6 Status:** **`VERIFIED`** (awaiting explicit authorization for M5).

## Session 10 — M4.5 Question-Answering API & Lightweight Follow-Up Conversations (2026-12-23)
- **Baseline Commit:** `f556781` (`main`, uncommitted M4.1–M4.5 changes).
- **Summary:**
  - Added `ResearchConversation` and `ResearchMessage` ORM models + Alembic migration `0005_m4_conversations`, extended `GroundedRAGService` with non-authoritative `<conversation_context>` follow-ups (`RAG_MAX_HISTORY_CHARS=1600`), added Pydantic Ask/SSE contracts (`backend/app/schemas/ask.py`), wired injectable dependencies (`backend/app/api/deps.py`), and exposed `POST /api/v1/ask` and `POST /api/v1/ask/stream` (`backend/app/api/routes/ask.py`, `backend/app/main.py`) enforcing JWT auth, tenant/project/source/conversation isolation, and 4-user-turn limit (`409` on turn 5).
  - Verified **94 passed, 1 skipped** inside Docker (`webmind_test` Postgres + Qdrant + MiniLM + opt-in Cross-Encoder), **90 passed, 5 skipped** on host SQLite (`38.00s`), `alembic heads` (`0005_m4_conversations`), OpenAPI schema verification, frontend `tsc`/`vitest`/`build`, and legacy v1 `py_compile`.
  - **Final M4.5 Status:** **`VERIFIED`** (awaiting explicit authorization for M4.6).

## Session 9 — M4.4 Grounded RAG Generation & Citation Handling (2026-12-23)
- **Baseline Commit:** `f556781` (`main`, uncommitted M4.1–M4.4 changes).
- **Summary:**
  - Implemented `backend/app/rag/` (`citations.py`, `service.py`, `__init__.py`) and validated `RAG_*` settings in `config.py` / `.env.example`, wiring `GroundedRAGService.answer()` and `answer_stream()` cleanly to `HybridRetriever.retrieve_with_trace()` and `LLMProvider` (`OllamaProvider` default, zero paid API keys).
  - Enforced 1-based `CitationItem` mapping, strict inline `[k]` validation separating ID validity, claim coverage, and lexical overlap heuristics, XML-escaped `<evidence>` untrusted-data boundaries, deterministic empty-retrieval refusal without LLM invocation, optional `RAG_MIN_TOP_RRF_SCORE` handling, and post-generation streaming validation (`RAGStreamEvent`).
  - Verified **89 passed, 1 skipped** inside Docker (live PostgreSQL 16 + live Qdrant `v1.13.4` + real MiniLM + opt-in Cross-Encoder), **85 passed, 5 skipped** on host SQLite (`34.88s`), **1/1** live Ollama `llama3.2:latest` grounded RAG smoke test (`11.50s`), frontend `tsc`/`vitest`/`build`, and v1 `py_compile`.
  - **Final M4.4 Status:** **`VERIFIED`** (awaiting explicit authorization for M4.5).

## Session 8 — M4.3 Local Cross-Encoder Reranking (2026-12-23)
- **Baseline Commit:** `f556781` (`main`, uncommitted M4.1–M4.3 implementation and verification updates).
- **Summary:**
  - Implemented `backend/app/retrieval/reranker.py` (`RerankerProvider`, `LocalCrossEncoderReranker`, lazy singleton cache, CPU fallback, batching), validated settings in `config.py`/`.env.example`, extended `HybridRetriever` with bounded post-DB-validation reranking, `use_reranker=False` bypass, and transparent `fallback_rrf` error diagnostics while preserving original `rrf_score` and retrieval ranks.
  - Verified **83 passed, 0 skipped** inside Docker (live PostgreSQL 16 + live Qdrant `v1.13.4` + real `all-MiniLM-L6-v2` + real `cross-encoder/ms-marco-MiniLM-L-6-v2`), **79 passed, 4 skipped** on host SQLite, Cross-Encoder cold/warm pool benchmarks (5/10/20 candidates, CPU memory `1110.03 MB` peak `VmHWM`), 4-way IR comparison (`dense_only`, `sparse_only`, `hybrid_rrf`, `hybrid_rrf_ce`), frontend `tsc`/`vitest`/`build`, and v1 `py_compile`.
  - **Final M4.3 Status:** **`VERIFIED`** (subsequently aligned to the lean product roadmap: Hybrid Dense + BM25 + RRF set as default with `RERANKER_ENABLED=false`; **83/83** Docker live and **79 passed, 4 skipped** host re-verified; awaiting explicit authorization for M4.4).

## Session 7 — M4.2 Hybrid Retrieval Fusion (RRF) (2026-12-23)
- **Baseline Commit:** `f556781` (`main`, uncommitted M4.1+M4.2 implementation and verification updates).
- **Summary:**
  - Implemented `backend/app/retrieval/fusion.py` (`reciprocal_rank_fusion()`), `backend/app/retrieval/hybrid.py` (`HybridRetriever`, `retrieve_with_trace()`), `HybridCandidateTrace` / `HybridRetrievalTrace` / `HybridRetrievalResult` in `types.py`, and validated RRF settings in `config.py` / `.env.example`.
  - Enforced authoritative PostgreSQL active-version hydration after fusion so stale versions, deleted chunks, or cross-workspace/project/source candidates are dropped cleanly (`dropped_invalid_count` tracked).
  - Verified **77 passed, 0 skipped** inside Docker (live PostgreSQL 16 + live Qdrant `v1.13.4` + real 384-dim `all-MiniLM-L6-v2`), **74 passed, 3 skipped** on host SQLite, live 20-query IR benchmark (`hybrid_rrf`: `R@5=1.0000`, `R@10=1.0000`, `MRR@10=1.0000`, `NDCG@10=1.0000`, `med=68.49ms`, `p95=72.85ms`), frontend `tsc`/`vitest`/`build`, and legacy v1 `py_compile`.
  - **Final M4.2 Status:** **`VERIFIED`** (`M4 Overall: IN PROGRESS`, awaiting authorization for M4.3).

## Session 6 — M4.1 Retrieval Foundation (2026-12-22)
- **Baseline Commit:** `f556781` (`main`, uncommitted M4.1 implementation and verification updates).
- **Summary:**
  - Implemented M4.1 foundation only (strictly excluding RRF, Cross-Encoder, RAG generation, citations, conversation rewriting, API routes, and Ask UI):
    - `backend/alembic/versions/0004_m4_hybrid_retrieval.py` (`ix_documents_ws_active_version`, PostgreSQL-only `GENERATED ALWAYS` `tsvector` `search_vector` + GIN index).
    - Extended `QdrantStore.search()` with `MatchAny` `source_ids` filter and empty-list short-circuit; added retrieval config fields in `backend/app/core/config.py`.
    - Created `backend/app/retrieval/` (`types.py`, `hydration.py`, `dense.py`, `sparse.py`) enforcing corpus-wide `(N, avgdl, df(t))` BM25 scoring with PostgreSQL/Python `[a-z0-9]+` tokenizer parity, active-version hydration (`Document.active_version_id == DocumentChunk.document_version_id`), and strict workspace/project/source isolation.
  - Added `backend/tests/test_retrieval_foundation.py` (8 unit + live PostgreSQL/Qdrant/`all-MiniLM-L6-v2` integration tests, including `>256-char` `0004` generated-column parity fix verified against PostgreSQL 16) and verified **71 passed, 0 skipped** inside Docker (`webmind_test` + live Qdrant `http://qdrant:6333` + `RUN_REAL_EMBEDDING_TESTS=1`), **68 passed, 3 skipped** on host SQLite, BM25 baseline across 1k (`68.92ms`/`56.25ms`), 10k (`739.80ms`/`526.56ms`), and 20k (`1399.42ms`/`937.00ms`) chunks, `alembic heads` (`0004_m4_hybrid_retrieval`), frontend `tsc`/`vitest`/`build`, and legacy v1 `py_compile`.
  - **Final M4.1 Status:** **`VERIFIED`** (`M4 Overall: IN PROGRESS`).

## Session 5 — Post-Migration (`E:`) Live M3 Final Verification (2026-12-22)
- **Baseline Commit:** `47215ea` (`main`).
- **Summary:**
  - Verified Docker Desktop WSL migration (`CustomWslDistroDir = E:\DockerData\DockerDesktopWSL`), preserved all 5 persistent volumes and existing PostgreSQL/Qdrant/MinIO datasets, and restored all 7 runtime services without rebuilding images.
  - Re-ran and passed all post-migration M3 verification checks on `E:`: **63/63** Docker live `pytest` (`webmind_test` PostgreSQL + live Qdrant), live MinIO CRUD & outbox backoff/retry, default SSRF blocking (`422`), full controlled E2E crawl (`StaticPageFetcher` + Playwright Chromium + MinIO + `all-MiniLM-L6-v2` + Qdrant), dedup + v2 versioning + stale v1 cleanup, single crawl + cancellation + deletion lifecycle, workspace isolation, Celery stale `PROCESSING` & stuck `INDEXING` recovery, container restart persistence, container `all-MiniLM-L6-v2` latency (`6.538s` load, `0.061s`/`0.037s` batch=32, `966.48 MB` `VmHWM`), host `pytest` (**62 passed, 1 skipped**), frontend (`tsc --noEmit`, **2 passed** Vitest, `vite build`, `HTTP 200`), and `py_compile`.
  - **Final M3 Status:** **`VERIFIED`**.

## Session 4 — M3 Final Live Verification & Milestone Closure (2026-12-22)
- **Baseline Commit:** `bf18495` (local uncommitted fixes & closure docs ready for review/commit).
- **Summary:**
  - Brought up all 7 Docker Compose services (`postgres`, `redis`, `qdrant`, `minio`/`minio-init`, `backend`, `worker`, `frontend`) on Docker Desktop (`29.10.2`); fixed Playwright driver `libatomic1` in `backend/Dockerfile` and Chainguard MinIO `mc ready` healthcheck in `docker-compose.yml`.
  - Verified PostgreSQL `0003_m3_ingestion_pipeline (head)` (12 tables, 33 constraints including deferrable composite `fk_documents_active_version_same_doc`, 50 indexes), Redis `PING`, Celery `inspect ping/registered`, MinIO bucket creation, and `/api/v1/system/ingestion-health` = `ok`.
  - Fixed stale-vector cleanup gap (`PageIngestionOutcome.cleanup_outbox_event_id` wired into `crawl_tasks.py`), Phase 6 recovery (`OUTBOX_PROCESSING_TIMEOUT_SECONDS=300` lease reclamation + `reconcile_stuck_indexing_jobs()`), and DNS mock scoping for live TCP PostgreSQL tests.
  - Executed **63/63** `pytest` tests inside Docker against live PostgreSQL (`webmind_test`) and live Qdrant (`http://qdrant:6333`), **62 passed, 1 skipped** host `pytest`, frontend `tsc --noEmit` + **2 passed** Vitest + `vite build`, full live E2E crawl (`StaticPageFetcher` + real Chromium Playwright + MinIO + `all-MiniLM-L6-v2` + Qdrant + Celery recovery), SSRF rejection, workspace isolation, deletion lifecycle, and persistence across `docker compose restart`.
  - Marked **M3 `VERIFIED`**; then gracefully stopped all WebMind containers (`docker compose stop`, preserving all 5 volumes: `postgres_data`, `qdrant_data`, `redis_data`, `minio_data`, `hf_cache`) to pause for Docker Desktop storage migration from `C:` to `E:`.

## Session 3 — M2 Database Audit, M3 Implementation & Security Audit (2026-12-11)
- **Summary:**
  - Completed M2 Database Architecture Audit (`docs/audits/M2_DATABASE_ARCHITECTURE_AUDIT.md`) with SQLite FK enforcement and Qdrant search/delete fixes.
  - Implemented M3: Alembic `0003_m3_ingestion_pipeline`, `CrawlJob` / `DocumentVersion` / `DocumentChunk` / `VectorCleanupOutbox` models, `session_scope()` + Celery worker pool disposal, Celery/Redis worker tasks, SSRF-hardened static & Playwright crawler, S3/MinIO storage, `StructureAwareChunker`, local `SentenceTransformersEmbeddingProvider`, versioned Qdrant indexing, transactional outbox reconciliation, M3 APIs + diagnostics, and React crawl monitor UI.
  - Completed Phase 2 targeted audit & fixes: resolved late-bound `socket.getaddrinfo` default args, added row locking (`with_for_update` / PostgreSQL `SKIP LOCKED`) and UTC tz handling in `outbox_service.py` / `crawl_tasks.py`, added composite deferrable `fk_documents_active_version_same_doc` integrity constraint, and wired S3 `storage_key` deletion cleanup into workspace/project/source delete flows.
  - Started Phase 3 Docker checks: replaced removed Docker Hub `minio/minio` & `minio/mc` images with `cgr.dev/chainguard/minio:latest` (`pull` verified); live Docker Compose build paused by user before completion so live PostgreSQL/Redis/Celery/MinIO/Qdrant E2E remains pending (`M3 IN PROGRESS`).
  - Verified **61 passed, 1 skipped** backend `pytest` cases, frontend `tsc --noEmit` + **2 passed** Vitest + `vite build`, offline `alembic heads` (`0003`), `docker compose config -q`, and v1 `py_compile`; pushed to `origin/main`.

## Session 2 — M1 Final Verification + M2 Implementation (2026-12-09)
- **Baseline Commit:** `eb097a1733013610d9c2065da95eb2f38a7fc0c6` (changes staged in working tree, uncommitted per user instruction).
- **Summary:**
  - Verified M1 end-to-end on Docker Desktop (`postgres`, `redis`, `qdrant`, `backend`, `frontend`), PostgreSQL restart persistence (`SystemProbe`), and Docker-to-host Ollama (`http://host.docker.internal:11434`). Marked **M1 `VERIFIED`**.
  - Implemented M2: PostgreSQL domain schema + Alembic `0002_m2_workspace_domain`, Argon2id + JWT auth + rate limiting, workspace/project/source/document APIs with role authorization and tenant isolation, persistent `QdrantStore` foundation, and React/Zustand/TanStack Query auth & dashboard UI.
  - Verified **31/31** `pytest` tests inside Docker against live PostgreSQL and live Qdrant, **2/2** frontend Vitest tests + TypeScript + Vite build, and live M2 Compose persistence across `docker compose restart postgres`. Marked **M2 `VERIFIED`**.

## Session 1 — M1 Foundation + Zero Paid LLM Architecture (2026-12-09)
- **Baseline Commit:** `eb097a1733013610d9c2065da95eb2f38a7fc0c6` (working tree holds M1 implementation and preserved unstaged `notes.txt` deletion).
- **Summary:**
  - Completed repository audit and created `PROJECT_CONTEXT.md`, `PROJECT_STATUS.md`, `DEVELOPMENT_ROADMAP.md`, `ARCHITECTURE.md`, `DEVELOPMENT_RULES.md`, `ADR-001`–`ADR-005`, testing docs, and handover docs.
  - Built `backend/` (FastAPI, Pydantic settings with zero paid API key requirement, JSON logging, error handlers, SQLAlchemy, Alembic `0001_initial_system_probes`, `LLMProvider` abstraction, `OllamaProvider`, `FreeHostedProvider` base contract, `detect_hardware()`).
  - Built `frontend/` (React, TypeScript, Vite, Tailwind shell + `/api/v1/health` card) and `docker-compose.yml` (`postgres`, `redis`, `qdrant`, `backend`, `frontend`).
  - Verified 20/20 `pytest` tests (mocked LLM + SQLite), frontend `typecheck` + `vite build`, live `uvicorn`+`vite` HTTP smoke, v1 module checks, and live `llama3.2:latest` evaluation (8/8 workloads + streaming).
  - **Open Gate:** Live Docker Compose + PostgreSQL restart verification blocked because Docker Desktop daemon is not running; M1 left `IN PROGRESS`.
