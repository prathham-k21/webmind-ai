# WebMind AI 2.0 — Test Results

**Last Updated:** 2026-12-09  
**Current Milestone:** M2 — Workspace Domain Model & Knowledge Base CRUD (`VERIFIED`)

## 1. M2 Automated & Integration Test Results

| Check | Command | Status | Observed Result |
|---|---|---|---|
| Docker Live PostgreSQL + Qdrant Suite | `docker compose exec -T -e TEST_DATABASE_URL="postgresql+psycopg://webmind:***@postgres:5432/webmind_test" -e TEST_QDRANT_URL="http://qdrant:6333" backend python -m pytest -v` | `PASSED` | **31 passed** in `4.94s` (`0` skipped). Verified Argon2id, JWT & expiration, auth rate limiting, Alembic `0001`+`0002` upgrade/downgrade on PostgreSQL, workspace/project/source/document CRUD, role permissions, cross-workspace isolation, mocked LLM provider, and live Qdrant persistence. |
| Host Unit Suite (SQLite + In-Memory Qdrant) | `cd backend; python -m pytest -v` | `PASSED` | **30 passed, 1 skipped** in `4.84s` (`test_live_qdrant_service_persistence` skipped when `TEST_QDRANT_URL` unset). |
| Frontend Typecheck, Vitest & Build | `cd frontend; npm.cmd run typecheck; npm.cmd run test; npm.cmd run build` | `PASSED` | `tsc --noEmit` exit `0`; Vitest **2 passed** (`206ms`); `vite build` transformed 98 modules in `898ms`. |
| M2 Live Compose E2E & Restart Persistence | `alembic current`, `/api/v1/system/qdrant-health`, register -> login -> create workspace/project/source -> `docker compose restart postgres` -> re-fetch | `PASSED` | `0002_m2_workspace_domain (head)`; `qdrant-health: ok`; `POST_RESTART_COUNTS: 1 1 1 1`; `FRONTEND_STATUS: 200`. |

## 2. M1 & Local LLM Baseline Results (Verified Earlier)

- **M1 Docker Compose + PostgreSQL Restart Persistence + Ollama Host Connectivity:** `PASSED` (`SystemProbe` `id=1` survived `docker compose restart postgres`; `http://host.docker.internal:11434` connected to `llama3.2:latest` when running and returned clean `unavailable` when stopped).
- **Live Local Ollama Evaluation (`backend/scripts/eval_local_ollama.py`):** `PASSED` (`8/8` non-streaming workloads + streaming on `llama3.2:latest`, RTX 3050 Ti 4 GB VRAM).
- **v1 Preservation (`py_compile`, `src/chunker.py`, imports, `streamlit 1.56.0`):** `PASSED`.

## 3. Deferred / Not Run Checks

| Check | Status | Reason |
|---|---|---|
| Chrome DevTools live UI attach | `NOT RUN (HOST SETTING)` | `DevToolsActivePort` not enabled on host Chrome; frontend verified via Vitest, `vite build`, and live HTTP `200`. |
| Multi-model local benchmark comparison | `NOT RUN` | Only `llama3.2:latest` pre-installed locally; scheduled for M7. |
| Full interactive v1 Streamlit + Gemini E2E | `NOT RUN` | Not executed in sandbox. |
