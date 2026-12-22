# WebMind AI 2.0 — Test Results

**Last Updated:** 2026-12-23  
**Current Milestone:** M4.6 — PDF Discovery, Bounded SSRF-Safe Download & Text Extraction (`VERIFIED`; M5 `PLANNED`)

## 1. M4.6 PDF Discovery, Ingestion & Citation Verification Results (2026-12-23)

| Check | Command / Environment | Status | Observed Result |
|---|---|---|---|
| Docker Live PostgreSQL + Qdrant + MiniLM + Cross-Encoder Suite | `docker compose exec -T backend python /tmp/m4_backend/run_live.py` (`TEST_DATABASE_URL=.../webmind_test`, `TEST_QDRANT_URL=http://qdrant:6333`, `RUN_REAL_EMBEDDING_TESTS=1`, `RUN_REAL_RERANKER_TESTS=1`, `PYTHONPATH=/tmp/m4_backend:/tmp/m4_deps`, `pytest -v`) | `PASSED` | **101 passed, 0 failed, 1 skipped** (`38 warnings`) in `44.18s`. Executed all 7 `tests/test_pdf_ingestion.py` tests including live PostgreSQL + Qdrant `execute_crawl_job` -> PDF page-aware chunking -> `HybridRetriever` `page_number` verification (`test_live_ollama_grounded_rag_smoke` skipped when `RUN_REAL_LLM_TESTS` unset). |
| Host Unit & Regression Suite | `python -m pytest backend\tests -v` (SQLite + in-memory Qdrant) | `PASSED` | **96 passed, 0 failed, 6 skipped** (`28 warnings`) in `37.65s`. Verified PDF settings limits, page-numbered extraction/empty-page/truncation, encrypted/corrupted/disguised-HTML/scanned PDF rejection, SSRF redirect/byte-cap/timeout guards, domain PDF crawl discovery, dedup/v2/snapshot cleanup, and `/api/v1/ask` PDF `page_number`/`page_numbers` citations. |
| Alembic Migration Graph Check | `Set-Location backend; python -m alembic heads` | `PASSED` | Single linear head `0005_m4_conversations (head)` (zero migration needed for M4.6). |
| Frontend & Legacy v1 Regressions | `npm.cmd --prefix frontend run typecheck`, `npm.cmd --prefix frontend test -- --run`, `npm.cmd --prefix frontend run build`, `python -m py_compile app.py ...` | `PASSED` | `tsc --noEmit` exit `0`; Vitest **2 passed** (`293ms`); `vite build` 99 modules (`894ms`); v1 `py_compile` exit `0`. |

## 2. M4.5 Ask API & Follow-Up Verification Results (2026-12-23)

| Check | Command / Environment | Status | Observed Result |
|---|---|---|---|
| Docker Live PostgreSQL + Qdrant + MiniLM + Cross-Encoder Suite | `docker compose exec -T backend python /tmp/m4_backend/run_live.py` (`TEST_DATABASE_URL=.../webmind_test`, `TEST_QDRANT_URL=http://qdrant:6333`, `RUN_REAL_EMBEDDING_TESTS=1`, `RUN_REAL_RERANKER_TESTS=1`, `pytest -v`) | `PASSED` | **94 passed, 0 failed, 1 skipped** (`34 warnings`) in `44.87s`. Executed all 5 `test_ask_api.py` tests against live PostgreSQL `0005_m4_conversations` and live Qdrant `v1.13.4` (auth/422 validation, workspace/project/source/conversation isolation, 4-turn enforcement + `409`, fresh KB retrieval on follow-ups, SSE `start`/`chunk`/`final`/`error` persistence & rollback, OpenAPI contract; `test_live_ollama_grounded_rag_smoke` skipped when `RUN_REAL_LLM_TESTS` unset). |
| Host Unit & Regression Suite | `Set-Location backend; python -m pytest -v` (SQLite + in-memory Qdrant) | `PASSED` | **90 passed, 0 failed, 5 skipped** (`25 warnings`) in `38.00s`. |
| Alembic Migration Graph Check | `Set-Location backend; python -m alembic heads` | `PASSED` | Single linear head `0005_m4_conversations (head)`. |
| Frontend & Legacy v1 Regressions | `Set-Location frontend; npm.cmd run typecheck; npx.cmd vitest run; npm.cmd run build` & `python -m py_compile app.py src/*.py` | `PASSED` | `tsc --noEmit` exit `0`; Vitest **2 passed** (`342ms`); `vite build` 99 modules (`900ms`); v1 `py_compile` exit `0`. |

## 2. M4.4 Grounded RAG & Citation Verification Results (2026-12-23)

| Check | Command / Environment | Status | Observed Result |
|---|---|---|---|
| Docker Live PostgreSQL + Qdrant + MiniLM + Cross-Encoder Suite | `docker compose exec -T backend python /tmp/m4_backend/run_live.py` (`TEST_DATABASE_URL=.../webmind_test`, `TEST_QDRANT_URL=http://qdrant:6333`, `RUN_REAL_EMBEDDING_TESTS=1`, `RUN_REAL_RERANKER_TESTS=1`, `pytest -v`) | `PASSED` | **89 passed, 0 failed, 1 skipped** (`30 warnings`) in `41.44s`. All 6 deterministic M4.4 RAG tests (config validation, citation policies/coverage, grounded context/diagnostics, insufficient-evidence & optional threshold, workspace/active-version/prompt-injection security, streaming contract & mid-stream error) passed against live Postgres/Qdrant (`test_live_ollama_grounded_rag_smoke` skipped without `RUN_REAL_LLM_TESTS`). |
| Live Local Ollama Grounded RAG Smoke Test (`llama3.2:latest`) | `RUN_REAL_LLM_TESTS=1`, `OLLAMA_BASE_URL=http://localhost:11434`, `python -m pytest -v -s tests/test_grounded_rag.py -k test_live_ollama_grounded_rag_smoke` | `PASSED` | **1 passed, 6 deselected** in `11.50s` against live `llama3.2:latest` (`Answer` referenced `ollama` with valid inline citation `[1]` and `insufficient_evidence=False`). |
| Host Unit & Regression Suite | `Set-Location backend; python -m pytest -v` (SQLite + in-memory Qdrant) | `PASSED` | **85 passed, 0 failed, 5 skipped** (`23 warnings`) in `34.88s` (PostgreSQL-only, live Qdrant, real MiniLM, real Cross-Encoder, and live Ollama tests skipped cleanly without opt-in flags). |
| Frontend & Legacy v1 Regressions | `Set-Location frontend; npm.cmd run typecheck; npx.cmd vitest run; npm.cmd run build` & `python -m py_compile app.py src/*.py` | `PASSED` | `tsc --noEmit` exit `0`; Vitest **2 passed** (`281ms`); `vite build` 99 modules (`846ms`); v1 `py_compile` exit `0`. |

## 2. M4.3 Local Cross-Encoder Reranking Verification Results (2026-12-23)

| Check | Command / Environment | Status | Observed Result |
|---|---|---|---|
| Docker Live PostgreSQL + Qdrant + MiniLM + Cross-Encoder Suite | `docker compose exec -T backend python /tmp/m4_backend/run_live.py` (`TEST_DATABASE_URL=.../webmind_test`, `TEST_QDRANT_URL=http://qdrant:6333`, `RUN_REAL_EMBEDDING_TESTS=1`, `RUN_REAL_RERANKER_TESTS=1`, `pytest -v`) | `PASSED` | **83 passed, 0 failed, 0 skipped** (`30 warnings`) in `36.49s`. Covered 5 new unit tests (lazy loading/singleton cache, CPU/CUDA selection, empty/whitespace inputs, load/predict failures, RRF+tie-break/bypass/fallback) + real `cross-encoder/ms-marco-MiniLM-L-6-v2` live reranking smoke test. |
| Cross-Encoder Pool Latency & Memory Benchmark | `evaluate_m43_reranker.py` inside `webmind-backend` (`device=cpu`, `batch_size=16`) | `PASSED` | Cold load: `7719.44 ms` (`VmRSS/VmHWM` `136.38 MB -> 900.80 MB`). Warm inference (10 runs): **pool=5** `med=29.13ms, p95=31.62ms`; **pool=10** `med=51.49ms, p95=55.77ms`; **pool=20** `med=109.68ms, p95=202.88ms` (`VmHWM=1004.66 MB`; `1110.03 MB` after loading MiniLM embedder too). |
| 4-Way Retrieval Quality Comparison (100 Chunks / 20 Queries) | `evaluate_m43_reranker.py` against live PostgreSQL + Qdrant + `all-MiniLM-L6-v2` + `ms-marco-MiniLM-L-6-v2` | `PASSED` | **Dense-only:** `R@5=1.0000, R@10=1.0000, MRR@10=1.0000, NDCG@10=0.9960, med=56.12ms, p95=59.29ms`. **Sparse-only:** `R@5=1.0000, R@10=1.0000, MRR@10=0.9375, NDCG@10=0.9531, med=5.58ms, p95=7.53ms`. **Hybrid RRF:** `R@5=1.0000, R@10=1.0000, MRR@10=1.0000, NDCG@10=1.0000, med=65.49ms, p95=70.64ms`. **Hybrid RRF + CE:** `R@5=0.9500, R@10=1.0000, MRR@10=0.9556, NDCG@10=0.9651, med=130.41ms, p95=140.41ms` (keyword-distractor suppression verified separately in live smoke test). |
| Host Unit & Regression Suite | `Set-Location backend; python -m pytest -v` (SQLite + in-memory Qdrant) | `PASSED` | **79 passed, 0 failed, 4 skipped** (`23 warnings`) in `33.65s` (re-verified after setting `RERANKER_ENABLED=false` default). |
| Docker Live Re-run (`RERANKER_ENABLED=false` default) | `docker compose exec -T backend python /tmp/m4_backend/run_live.py` | `PASSED` | **83 passed, 0 failed, 0 skipped** (`30 warnings`) in `38.25s`. |
| Frontend & Legacy v1 Regressions | `Set-Location frontend; npm.cmd run typecheck; npx.cmd vitest run; npm.cmd run build` & `python -m py_compile app.py src/*.py` | `PASSED` | `tsc --noEmit` exit `0`; Vitest **2 passed** (`268ms`); `vite build` 99 modules (`916ms`); v1 `py_compile` exit `0`. |

## 2. M4.2 Hybrid RRF Fusion Verification Results (2026-12-23)

| Check | Command / Environment | Status | Observed Result |
|---|---|---|---|
| Docker Live PostgreSQL + Qdrant + MiniLM Suite | `docker compose exec -T backend python /tmp/m4_backend/run_live.py` (`TEST_DATABASE_URL=.../webmind_test`, `TEST_QDRANT_URL=http://qdrant:6333`, `RUN_REAL_EMBEDDING_TESTS=1`, `pytest -v`) | `PASSED` | **77 passed, 0 failed, 0 skipped** (`29 warnings`) in `29.48s`. Covered 5 RRF unit tests + live PostgreSQL/Qdrant hybrid pipeline integration (overlapping/dense-only/sparse-only fusion, workspace/project/source isolation, stale `v1` exclusion, poisoned/deleted/cross-tenant candidate DB gate, `403`, and diagnostics). |
| M4.2 Evaluation Benchmark (100 Chunks / 20 Queries, Live Postgres + Qdrant + `all-MiniLM-L6-v2`) | `evaluate_m42_hybrid.py` inside `webmind-backend` | `PASSED` | **Dense-only:** `R@5=1.0000`, `R@10=1.0000`, `MRR@10=1.0000`, `NDCG@10=0.9960`, `med=59.86ms`, `p95=60.37ms`. **Sparse-only:** `R@5=1.0000`, `R@10=1.0000`, `MRR@10=0.9375`, `NDCG@10=0.9531`, `med=6.12ms`, `p95=7.76ms`. **Hybrid RRF:** `R@5=1.0000`, `R@10=1.0000`, `MRR@10=1.0000`, `NDCG@10=1.0000`, `med=68.49ms`, `p95=72.85ms`. |
| Host Unit & Regression Suite | `Set-Location backend; python -m pytest -v` (SQLite + in-memory Qdrant) | `PASSED` | **74 passed, 0 failed, 3 skipped** (`23 warnings`) in `33.56s`. |
| Frontend & Legacy v1 Regressions | `Set-Location frontend; npm.cmd run typecheck; npx.cmd vitest run; npm.cmd run build` & `python -m py_compile app.py src/*.py` | `PASSED` | `tsc --noEmit` exit `0`; Vitest **2 passed** (`289ms`); `vite build` 99 modules (`934ms`); v1 `py_compile` exit `0`. |

## 2. M4.1 Retrieval Foundation Verification Results (2026-12-22)

| Check | Command / Environment | Status | Observed Result |
|---|---|---|---|
| Docker Live PostgreSQL + Qdrant + MiniLM Suite | `docker compose exec -T backend python /tmp/m4_backend/run_live.py` (`TEST_DATABASE_URL=.../webmind_test`, `TEST_QDRANT_URL=http://qdrant:6333`, `RUN_REAL_EMBEDDING_TESTS=1`, `pytest -v`) | `PASSED` | **71 passed, 0 failed, 0 skipped** (`28 warnings`) in `29.80s`. Verified `0004` generated `search_vector` (`tsvector`) + GIN index, 100% PostgreSQL/Python tokenizer & `avgdl` parity (empty, whitespace, punctuation, underscores, version strings, non-ASCII, >256-char tokens), `df(t)` single-count correctness, live 384-dim `all-MiniLM-L6-v2` + Qdrant smoke retrieval, tenant isolation (`403`), and `0003 -> 0004` data preservation. |
| Host Unit & Regression Suite | `Set-Location backend; python -m pytest -v` (SQLite + in-memory Qdrant) | `PASSED` | **68 passed, 0 failed, 3 skipped** (`23 warnings`) in `32.24s` (PostgreSQL parity, live Qdrant, and opt-in real MiniLM smoke test skipped when env vars unset on host). |
| BM25 PostgreSQL Baseline (1k / 10k / 20k Chunks) | `benchmark_bm25.py` inside `webmind-backend` against live PostgreSQL `webmind_test` | `PASSED` | **N=1,000:** common `68.92ms` (`1000` cands, stats `47.00ms`), rare `56.25ms` (`6` cands, stats `50.33ms`, `VmRSS=150.48 MB`). **N=10,000:** common `739.80ms` (`10000` cands, stats `505.42ms`, `VmRSS=184.11 MB`), rare `526.56ms` (`51` cands, stats `483.82ms`). **N=20,000:** common `1399.42ms` (`20000` cands, stats `923.91ms`, `VmHWM=274.61 MB`), rare `937.00ms` (`101` cands, stats `927.10ms`). |
| Alembic Migration Graph Check | `Set-Location backend; python -m alembic heads` | `PASSED` | Single linear head `0004_m4_hybrid_retrieval (head)`. |
| Frontend & Legacy v1 Regressions | `Set-Location frontend; npm.cmd run typecheck; npx.cmd vitest run; npm.cmd run build` & `python -m py_compile app.py src/*.py` | `PASSED` | `tsc --noEmit` exit `0`; Vitest **2 passed** (`337ms`); `vite build` 99 modules (`835ms`); v1 `py_compile` exit `0`. |

## 2. M3 Final Live Verification Results (2026-12-22)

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

## 3. Historical Baseline Results

- **M2 Live Docker PostgreSQL + Qdrant Suite (`f23d48b`):** **31 passed** (`0` skipped) in `4.94s`.
- **M1 Live Ollama Evaluation (`llama3.2:latest`):** `8/8` workloads + streaming passed.
