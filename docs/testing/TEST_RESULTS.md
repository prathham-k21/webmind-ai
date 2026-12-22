# WebMind AI 2.0 — Test Results

**Last Updated:** 2026-12-22  
**Current Milestone:** M3 — Asynchronous Crawling & Ingestion Pipeline (`VERIFIED`)

## 1. M3 Final Live Verification Results (2026-12-22)

| Check | Command / Environment | Status | Observed Result |
|---|---|---|---|
| Docker Engine, Storage Migration & Compose | `docker info`, `settings-store.json`, `docker compose ps -a` | `PASSED` | Docker `29.10.2` running on **`E:\DockerData\DockerDesktopWSL`**; all 5 persistent volumes preserved and all 7 runtime services up without rebuild. |
| Live PostgreSQL `0003` Migration & Catalog Inspection | `alembic current`, `alembic heads`, `psql -d webmind` | `PASSED` | `0003_m3_ingestion_pipeline (head)`; verified 4 M3 tables, `fk_documents_active_version_same_doc` (`condeferrable=t, condeferred=t`), `uq_document_versions_id_document_id`, `uq_*_url_hash`, and intact M2 + M3 rows. |
| Service & Broker Diagnostics | `redis-cli ping`, `celery inspect ping`, `/api/v1/system/ingestion-health` | `PASSED` | Redis `PONG`; `celery@7706ccd42c97` online; `/ingestion-health` returned `"status": "ok"`. |
| Docker Live PostgreSQL + Qdrant Suite | `docker compose exec -T backend ... TEST_DATABASE_URL=.../webmind_test TEST_QDRANT_URL=http://qdrant:6333 python -m pytest -v` | `PASSED` | **63 passed, 0 failed, 0 skipped** (`25 warnings`) in `15.53s` against isolated live PostgreSQL (`webmind_test`) and live Qdrant (`http://qdrant:6333`). |
| MinIO CRUD & Live Outbox Retry Backoff | `minio_and_retry_probe.py` against `webmind-minio` & `webmind-postgres` | `PASSED` | Verified MinIO `put_object` (`58 B`), `exists`, `get_object`, `delete_object`; verified outbox backoff (`attempts=1 PENDING -> attempts=2 FAILED -> include_failed=True COMPLETED`). |
| Live Default SSRF API Rejection | `e2e_ssrf_probe.py` against `http://localhost:8000` (`CRAWL_ALLOW_PRIVATE_NETWORKS=false`) | `PASSED` | Returned `HTTP 422` for `127.0.0.1`, `localhost`, `169.254.169.254`, and `10.0.0.1`. |
| Live E2E Pipeline (API -> Redis -> Celery -> MinIO + Qdrant) | `e2e_live_pipeline.py` against controlled Docker HTTP site + Playwright + `all-MiniLM-L6-v2` | `PASSED` | Domain crawl `processed_pages=4` (`/`, `/about`, `/docs`, `/spa` via Playwright), `failed_pages=1` (`robots.txt`); unchanged crawl dedup (`[1]`); v2 crawl (`[2, 1]`) snapshots in MinIO & stale v1 vectors deleted in Qdrant; single crawl, cancellation (`200`), deletion (`204`, zero orphans), Bob isolation (`403` / `0` Qdrant hits), Celery recovery (`processed=1, completed=1, finalized_jobs=1`). |
| Container Restart & Persistence (`E:`) | `docker compose restart postgres redis qdrant minio backend worker frontend` + `post_restart_verify.py` | `PASSED` | `ingestion-health: ok`, `worker_count: 1`, `allow_private_networks: False`, `[2, 1]` versions survived, MinIO v2 snapshot survived, Qdrant returned `4` hits (`top_score=0.7177`), `FRONTEND_HTTP=200`. |
| Container Real Embedding Benchmark (`E:`) | Inside `webmind-backend` with `sentence-transformers/all-MiniLM-L6-v2` | `PASSED` | `device=cpu`, `dim=384`, load `6.538s`, first `batch=32` `0.061s`, warm `batch=32` `0.037s`, peak `VmHWM=966.48 MB`. |
| Host Unit & Pipeline Suite | `cd backend; python -m pytest -v` | `PASSED` | **62 passed, 1 skipped** (`23 warnings`) in `30.97s` (`test_live_qdrant_service_persistence` skipped when `TEST_QDRANT_URL` unset on host). |
| Frontend & v1 Regressions | `npm.cmd run typecheck; npx.cmd vitest run; npm.cmd run build`; `py_compile` | `PASSED` | `tsc --noEmit` exit `0`; Vitest **2 passed** (`280ms`); `vite build` 99 modules (`872ms`); `py_compile` on all 6 v1 files exit `0`. |

## 2. Historical Baseline Results

- **M2 Live Docker PostgreSQL + Qdrant Suite (`f23d48b`):** **31 passed** (`0` skipped) in `4.94s`.
- **M1 Live Ollama Evaluation (`llama3.2:latest`):** `8/8` workloads + streaming passed.
