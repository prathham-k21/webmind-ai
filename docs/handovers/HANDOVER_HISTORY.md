# Handover History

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
