# WebMind AI 2.0 — Project Status

**Last Updated:** 2026-12-22  
**Current Milestone:** M3 — Asynchronous Crawling & Ingestion Pipeline (`VERIFIED`)  
**Milestone Status:** M1 `VERIFIED` | M2 `VERIFIED` | M2 DB Audit `COMPLETED` | M3 `VERIFIED`

## 1. Repository Audit Summary & Canonical Identity

- **Branch:** `main` (tracking `origin/main` at `https://github.com/prathham-k21/webmind-ai.git`)
- **Latest Commit:** `47215ea` (`fix: verify WebMind AI 2.0 M3 live pipeline, crash recovery, and handover docs`; post-migration `E:` verification & handover docs updated locally)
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

### Planned (M4–M8)

- M4: Hybrid retrieval (Dense + BM25 + RRF), local Cross-Encoder reranking, passage-level citations.
- M5: Grounded conversational research & streaming via `LLMProvider`.
- M6: LangGraph multi-source agentic research, contradiction detection, evidence verification.
- M7: Research reports, exports, Ragas + multi-model local benchmark suite.
- M8: Security hardening (including non-root Celery/backend user & SSRF egress proxy), OpenTelemetry, CI/CD, v1 retirement readiness.
