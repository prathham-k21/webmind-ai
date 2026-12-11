# WebMind AI 2.0 — Project Status

**Last Updated:** 2026-12-11  
**Current Milestone:** M3 — Asynchronous Crawling & Ingestion Pipeline (`IN PROGRESS` — Code, Security Audit Fixes & Host Suite Complete; Live Container Suite Deferred)  
**Milestone Status:** M1 `VERIFIED` | M2 `VERIFIED` | M2 DB Audit `COMPLETED` | M3 `IN PROGRESS` (`READY WITH CONDITIONS`)

## 1. Repository Audit Summary & Canonical Identity

- **Branch:** `main` (tracking `origin/main` at `https://github.com/prathham-k21/webmind-ai.git`)
- **Pre-Session Baseline Commit:** `f23d48b`
- **Existing v1 Codebase:** Intact (`app.py`, `src/`), compiling cleanly.

## 2. Capability Matrix (Separated by Verification State)

### Existing v1 Capabilities (Preserved)

- Streamlit single-page RAG UI (`app.py`), static scraping (`src/scraper.py`), word chunking (`src/chunker.py`), in-memory Qdrant (`src/vector_db.py`), Gemini engine (`src/engine.py`), URL/token helpers (`src/utils.py`).

### Verified in M1 & Zero-Paid-LLM Architecture

- Root/testing/handover/ADR documentation (`ADR-001` through `ADR-005`).
- FastAPI modular monolith (`backend/app/`) with Pydantic settings validation, structured JSON logging, uniform error envelopes, CORS, `/health`, `/api/v1/health`, `/api/v1/system/probes`.
- Provider-independent `LLMProvider` (`OllamaProvider`, `FreeHostedProvider` base contract with zero silent paid fallback, `detect_hardware()`, zero mandatory paid API keys).
- Live local inference evaluation on `llama3.2:latest` (`8/8` non-streaming workloads + streaming passed).

### Verified in M2 & M2 Database Audit

- PostgreSQL domain models & Alembic migration `0002_m2_workspace_domain`: `users`, `workspaces`, `workspace_members`, `projects`, `data_sources`, `documents`.
- Argon2id password hashing, JWT Bearer auth, rate-limited `/api/v1/auth/register` & `/api/v1/auth/login`, `/api/v1/auth/me`.
- Workspace-scoped, role-enforced CRUD APIs: `/api/v1/workspaces`, `/api/v1/projects`, `/api/v1/sources`, `/api/v1/documents`.
- Persistent `QdrantStore` with mandatory `workspace_id` + `embedding_model` filtering and dimension mismatch rejection.
- M2 DB audit (`docs/audits/M2_DATABASE_ARCHITECTURE_AUDIT.md`) completed cleanly.

### Implemented & Host-Tested in M3 (+ Security Audit Fixes)

- **Alembic `0003_m3_ingestion_pipeline` & Models:** SHA-256 `url_hash` deduplication constraints replacing unrestricted `VARCHAR(2048)` unique B-tree indexes, `crawl_jobs`, `document_versions` (with `uq_document_versions_id_document_id`), `document_chunks`, `vector_cleanup_outbox`, and composite deferrable FK `fk_documents_active_version_same_doc` preventing a document's `active_version_id` from referencing another document's version. Verified linear history `0001 -> 0002 -> 0003 (head)` and upgrade/downgrade on SQLite; live PostgreSQL execution pending Docker Compose startup.
- **Worker Session Lifecycle & Celery Foundation:** `session_scope()`, configurable pooling, `worker_process_init`/`worker_process_shutdown` `dispose_engine()` hooks (`backend/app/db/session.py`, `backend/app/workers/celery_app.py`), row-locked (`with_for_update()`) `CrawlJob` claiming (`crawl_tasks.py`), and `ingestion_tasks.py`/`vector_tasks.py`/`cleanup_tasks.py`.
- **SSRF-Hardened Static & Playwright Crawler (`backend/app/ingestion/`):** Scheme/credential/hostname/IPv4/IPv6/mapped-IPv4 blocking, DNS + manual redirect re-validation, executable & content-type filtering, streaming byte caps, per-domain delays, robots.txt + sitemap discovery, SPA JS-fallback to `PlaywrightBrowserFetcher`, and structured HTML parsing. *(Residual DNS TOCTOU window between pre-check and `urllib3`/Chromium connect documented in [KNOWN_ISSUES.md](docs/testing/KNOWN_ISSUES.md).)*
- **Object Storage (`backend/app/storage/`) & Deletion Lifecycle:** `S3ObjectStorage` (`cgr.dev/chainguard/minio:latest` in `docker-compose.yml`) and `InMemoryObjectStorage`. Workspace/project/source deletions collect associated `storage_key`s and enqueue deletion cleanup alongside Qdrant vector deletion inside `vector_cleanup_outbox`.
- **Versioning, Chunking, Embeddings & Transactional Outbox:** `ingest_crawled_page` with content-hash deduplication and immutable versions; `StructureAwareChunker`; local `SentenceTransformersEmbeddingProvider` with CPU fallback & cached model loading; `QdrantStore` versioned payloads & stale-vector deletion; row-locked (`with_for_update()`, PostgreSQL `SKIP LOCKED`) `outbox_service.py` exponential backoff, UTC normalization, and reconciliation.
- **M3 APIs & Diagnostics:** `/api/v1/crawl-jobs` (`POST`, `GET`, `GET /{id}`, `POST /{id}/cancel`), `POST /api/v1/sources/{id}/crawl`, `/api/v1/documents/{id}/versions`, `/api/v1/documents/{id}/chunks`, pagination, and `/api/v1/system/{redis-health,worker-health,storage-health,ingestion-health,outbox,outbox/reconcile}`.
- **Frontend M3 UI (`frontend/`):** Crawl mode selector, Start/Retry Crawl, polling Crawl Monitor (2.5s active polling + cancel), and Document Versions browser.
- **Docker Compose Readiness:** Updated `docker-compose.yml` to use `cgr.dev/chainguard/minio:latest` after Docker Hub `minio/minio` & `minio/mc` pulls failed (`pull access denied`); `docker compose config -q` passes, while full image build (`docker compose up --build -d`) was paused by user request before completion.

### Planned (M4–M8)

- M4: Hybrid retrieval (Dense + BM25 + RRF), local Cross-Encoder reranking, passage-level citations.
- M5: Grounded conversational research & streaming via `LLMProvider`.
- M6: LangGraph multi-source agentic research, contradiction detection, evidence verification.
- M7: Research reports, exports, Ragas + multi-model local benchmark suite.
- M8: Security hardening, OpenTelemetry, CI/CD, v1 retirement readiness.
