# WebMind AI 2.0 — Known Issues & Technical Limitations

**Last Updated:** 2026-12-11

## 1. M3 Open Blockers & Environment Conditions

1. **Live Container E2E Suite Deferred:** Full `docker compose up --build -d` build was stopped by the user (`stop for now verify and push on github`) before live PostgreSQL (`0003`), Redis, Celery worker, MinIO, Qdrant, and real `all-MiniLM-L6-v2` execution. M3 remains **`IN PROGRESS` (`READY WITH CONDITIONS`)** until the live container suite runs.
2. **Docker Hub MinIO Image Removal Resolved in Compose:** `minio/minio` and `minio/mc` failed with `pull access denied`. Updated `docker-compose.yml` to use `cgr.dev/chainguard/minio:latest` (UID `65532`, bundled `mc`, `/dev/tcp` HTTP healthcheck). Note that host bind-mounts on Linux would require UID `65532` ownership; named Docker volume `minio_data` is configured in Compose.
3. **Host `boto3` Installation Timeout:** Installing `boto3` directly in the Windows host Python environment timed out fetching `botocore` from PyPI; `S3ObjectStorage` imports `boto3` lazily so host tests pass with `InMemoryObjectStorage`, while Docker builds install `boto3`.
4. **Live Sentence Transformers Weight Download Not Yet Run:** Standard unit tests use deterministic test doubles; real `all-MiniLM-L6-v2` load/embedding latency must still be measured inside the container (`hf_cache` volume).

## 2. Phase 2 Security & Concurrency Audit Findings

1. **SSRF / DNS Rebinding Residual Risk (TOCTOU):** `validate_safe_url()` validates DNS resolution before `requests.Session.get()` / Playwright `page.goto()` and re-validates every redirect hop, **but neither `urllib3` nor Chromium pins TCP sockets strictly to the pre-validated IP**. A short-TTL DNS rebinding attack between DNS check and socket connect, or Playwright side-channels (DNS prefetch/WebRTC) and post-render byte limit enforcement (`page.content()`), remain residual risks unless isolated behind an egress proxy/network firewall in M8/production.
2. **Crash Between Outbox Completion & CrawlJob Completion:** If a worker commits `VectorCleanupOutbox` completion (`vec_db`) and crashes before committing `CrawlJob.status = COMPLETED` (`done_db`), the `CrawlJob` row remains in `indexing` (which blocks concurrent re-enqueue until cancelled or cleared).
3. **Outbox Concurrency Fixed:** Added `.with_for_update()` row locking and `PROCESSING` skip guard in `outbox_service.py` / `crawl_tasks.py`, PostgreSQL `SKIP LOCKED` in `reconcile_pending_outbox()`, and `.astimezone(UTC)` retry timestamp handling.
4. **Object Storage Deletion & Active Version FK Fixed:** Added snapshot `storage_key` cleanup into deletion outbox events (`workspaces.py`, `projects.py`, `sources.py`) and composite deferrable FK `fk_documents_active_version_same_doc` (`0003` + models). Note: if S3/MinIO cleanup inside `process_outbox_event` fails because MinIO is down, deletion stays retryable via `VectorCleanupOutbox`.

## 3. Existing WebMind AI v1 Issues & Limitations (Preserved Untouched)

1. **Ephemeral In-Memory Qdrant (`src/vector_db.py`):** Loses indexed state on restart.
2. **Playwright Unused (`src/scraper.py`):** Only uses `requests.get`.
3. **Dense-Only Top-5 Retrieval (`src/engine.py`):** Lacks BM25/RRF/Cross-Encoder and citations.
4. **Paid Cloud API Coupling (`src/engine.py`):** Relies on `google-genai` (`GEMINI_API_KEY`).

## 4. Minor Warnings & Environment Notes

- **Pytest Warnings (23):** `HTTP_422_UNPROCESSABLE_ENTITY` deprecation warning in Starlette `>=1.0`, and local Qdrant payload index `UserWarning`.
- **Windows PowerShell Execution Policy:** Use `npm.cmd` and `npx.cmd` in `frontend/`.
- **Existing Postgres Password Sync Note:** If reusing an existing M2 `webmind-ai_postgres_data` Docker volume alongside a newly generated `.env` `POSTGRES_PASSWORD`, align the DB role password (`ALTER USER`) or recreate the dev volume before launching Compose.
