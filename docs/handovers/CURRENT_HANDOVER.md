# Current Handover

**Completed Milestones:** M1 (`VERIFIED`), M2 (`VERIFIED`), M2 Database Architecture Audit (`COMPLETED`)  
**Current Milestone:** M3 — Asynchronous Crawling & Ingestion Pipeline (`IN PROGRESS` — Code, Audit Fixes & Host Suite Complete; Live Container Verification Deferred)  
**Repository:** `https://github.com/prathham-k21/webmind-ai.git` (`main`)

## 1. Completed Work (2026-12-11)

- Implemented full M3 foundation and pipeline:
  - Alembic `0003_m3_ingestion_pipeline` (`url_hash` dedup, `crawl_jobs`, `document_versions`, `document_chunks`, `vector_cleanup_outbox`, composite deferrable `fk_documents_active_version_same_doc`, `uq_document_versions_id_document_id`).
  - Worker `session_scope()`, pool settings, Celery worker init/shutdown `dispose_engine()`, `crawl_tasks.py`, `ingestion_tasks.py`, `vector_tasks.py`, `cleanup_tasks.py`.
  - SSRF-hardened static & Playwright crawler (`backend/app/ingestion/`), dynamic `resolver` late-binding fix, S3/MinIO object storage (`backend/app/storage/`), `StructureAwareChunker`, local `SentenceTransformersEmbeddingProvider`, `QdrantStore` versioned payloads & cleanup, and row-locked transactional `outbox_service.py` with snapshot `storage_key` deletion cleanup.
  - Crawl job APIs, document version/chunk APIs, ingestion/outbox diagnostics, and React crawl monitoring dashboard.
- Completed Phase 2 targeted code audit and applied fixes (`with_for_update` / `SKIP LOCKED` outbox & `CrawlJob` locking, UTC retry normalization, S3 snapshot cleanup on delete, cross-document `active_version_id` DB constraint, residual DNS rebinding & worker crash findings documented).
- Started Phase 3 Docker validation: switched `docker-compose.yml` MinIO images from removed Docker Hub `minio/minio` & `minio/mc` to `cgr.dev/chainguard/minio:latest` (`minio` pulled and verified cleanly); full `docker compose up --build -d` paused by user prior to container completion.

## 2. Verified Test Results

- **Backend `pytest -v`:** **61 passed, 1 skipped** (`23 warnings`) in `15.37s` (host SQLite + in-memory Qdrant + mocked sites/embeddings/storage).
- **Frontend:** TypeScript (`tsc --noEmit`), Vitest (**2 passed**), and `vite build` passed.
- **Offline Alembic:** `0001 -> 0002 -> 0003_m3_ingestion_pipeline (head)`.
- **Compose Config:** `docker compose config -q` exited `0` against local `.env` and `.env.example`.

## 3. Exact Next Task

1. Run `docker compose up --build -d` (wait for `backend`, `worker`, and `frontend` image builds to complete). *(Note: if reusing an older `webmind-ai_postgres_data` volume whose password differs from `.env`, run `ALTER USER webmind WITH PASSWORD '...'` or reset the local volume.)*
2. Apply `alembic upgrade head` (`0003`) against live PostgreSQL, run the full `pytest` suite against live PostgreSQL + Qdrant (`TEST_DATABASE_URL`, `TEST_QDRANT_URL`), and verify `/api/v1/system/ingestion-health`.
3. Execute Phase 3 Steps 8–12 (real crawl against a local controlled test website, duplicate/changed/outbox-failure/retry/cancellation/deletion checks, container restart persistence across PostgreSQL/MinIO/Qdrant, and live `all-MiniLM-L6-v2` latency measurement), then mark **M3 `VERIFIED`** before starting M4.
