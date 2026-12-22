# WebMind AI 2.0 — Test Results

**Last Updated:** 2026-12-22  
**Current Milestone:** M3 — Asynchronous Crawling & Ingestion Pipeline (`VERIFIED`)

## 1. M3 Final Live Verification Results (2026-12-22)

| Check | Command / Environment | Status | Observed Result |
|---|---|---|---|
| Docker Engine & Compose Config | `docker info`, `docker compose config -q`, `docker compose ps -a` | `PASSED` | Docker `29.10.2` running; all 7 services up (`postgres`, `redis`, `minio`, `backend` healthy; `qdrant` ready; `worker` & `frontend` active; `minio-init` exited `0`). |
| Live PostgreSQL `0003` Migration & Catalog Inspection | `alembic current`, `alembic heads`, `psql -d webmind` | `PASSED` | `0003_m3_ingestion_pipeline (head)`; verified 12 tables, 33 constraints (incl. deferrable composite `fk_documents_active_version_same_doc`), 50 indexes; existing M2 records preserved. |
| Service & Broker Diagnostics | `redis-cli ping`, `celery inspect ping/registered`, `/api/v1/system/{redis,worker,qdrant,storage,ingestion}-health` | `PASSED` | Redis `PONG`; `celery@86306955b9f7` online with 4 registered tasks; `/ingestion-health` returned `"status": "ok"`. |
| Docker Live PostgreSQL + Qdrant Suite | `docker compose exec -T backend ... TEST_DATABASE_URL=.../webmind_test TEST_QDRANT_URL=http://qdrant:6333 python -m pytest -v` | `PASSED` | **63 passed, 0 failed, 0 skipped** (`25 warnings`) in `15.34s` against isolated live PostgreSQL (`webmind_test`) and live Qdrant (`http://qdrant:6333`). |
| Live Default SSRF API Rejection | `e2e_ssrf_probe.py` against `http://localhost:8000` (`CRAWL_ALLOW_PRIVATE_NETWORKS=false`) | `PASSED` | Returned `HTTP 422` for `127.0.0.1` (`ssrf_blocked_ip`), `localhost` (`ssrf_blocked_host`), `169.254.169.254` (`ssrf_blocked_ip`), and `10.0.0.1` (`ssrf_blocked_ip`). |
| Live E2E Pipeline (API -> Redis -> Celery -> MinIO + Qdrant) | `e2e_live_pipeline.py` against controlled Docker HTTP site + Playwright + `all-MiniLM-L6-v2` | `PASSED` | Domain crawl `processed_pages=4` (`/`, `/about`, `/docs`, `/spa` via Playwright), `failed_pages=1` (`robots.txt`), external links excluded; unchanged crawl deduplicated (`[1]`); v2 crawl created `[2, 1]` snapshots in MinIO & deleted stale v1 vectors in Qdrant; single crawl (`1` page), cancellation (`200`), deletion lifecycle (`204`, zero MinIO/Qdrant orphans), workspace isolation (`403` & `0` Qdrant hits for Bob), live Celery recovery (`processed=1, completed=1, finalized_jobs=1`). |
| Container Restart & Persistence | `docker compose restart postgres redis qdrant minio backend worker frontend` + `post_restart_verify.py` | `PASSED` | `ingestion-health: ok`, `worker_count: 1`, `allow_private_networks: False`, `[2, 1]` versions survived, MinIO v2 snapshot survived, Qdrant returned `4` hits (`top_score=0.7177`), `FRONTEND_HTTP=200`. |
| Container Real Embedding Benchmark | Inside `webmind-backend` with `sentence-transformers/all-MiniLM-L6-v2` | `PASSED` | `device=cpu`, `dim=384`, load `6.625s`, first `batch=32` `0.057s`, warm `batch=32` `0.038s`, peak `VmHWM=959.4 MB`. |
| Host Unit & Pipeline Suite | `cd backend; python -m pytest -v` | `PASSED` | **62 passed, 1 skipped** (`23 warnings`) in `30.88s` (`test_live_qdrant_service_persistence` skipped when `TEST_QDRANT_URL` unset on host). |
| Frontend & v1 Regressions | `npm.cmd run typecheck; npx.cmd vitest run; npm.cmd run build`; `py_compile` | `PASSED` | `tsc --noEmit` exit `0`; Vitest **2 passed** (`349ms`); `vite build` 99 modules (`873ms`); `py_compile` on all 6 v1 files exit `0`. |

## 2. Historical Baseline Results

- **M2 Live Docker PostgreSQL + Qdrant Suite (`f23d48b`):** **31 passed** (`0` skipped) in `4.94s`.
- **M1 Live Ollama Evaluation (`llama3.2:latest`):** `8/8` workloads + streaming passed.
