# WebMind AI 2.0 — Project Status

**Last Updated:** 2026-12-09  
**Current Milestone:** M2 — Workspace Domain Model & Knowledge Base CRUD  
**Milestone Status:** M1 `VERIFIED` | M2 `VERIFIED`

## 1. Repository Audit Summary & Canonical Identity

- **Branch:** `main` (tracking `origin/main` at `https://github.com/prathham-k21/webmind-ai.git`)
- **Latest Baseline Commit:** `eb097a1733013610d9c2065da95eb2f38a7fc0c6` (`Docs: Added project README`)
- **Working Tree Anomaly Preserved:** Unstaged `deleted: notes.txt` (0-byte initial-commit file) left untouched.
- **Existing v1 Codebase:** Intact (`app.py`, `src/`).

## 2. Capability Matrix (Separated by Verification State)

### Existing v1 Capabilities (Preserved)
- Streamlit single-page RAG UI (`app.py`), static scraping (`src/scraper.py`), word chunking (`src/chunker.py`), in-memory Qdrant (`src/vector_db.py`), Gemini engine (`src/engine.py`), URL/token helpers (`src/utils.py`).

### Verified in M1 & Zero-Paid-LLM Architecture
- Full root/testing/handover/ADR documentation (`ADR-001` through `ADR-005`).
- FastAPI modular monolith (`backend/app/`) with Pydantic settings validation, structured JSON logging, uniform error envelopes, CORS, `/health`, `/api/v1/health`, `/api/v1/system/probes`.
- Provider-independent `LLMProvider` (`OllamaProvider`, `FreeHostedProvider` base contract with zero silent paid fallback, `detect_hardware()`, zero mandatory paid API keys).
- Docker Compose stack (`postgres`, `redis`, `qdrant`, `backend`, `frontend`), live PostgreSQL persistence across container restart, and Docker-to-host Ollama connectivity (`http://host.docker.internal:11434`).
- Live local inference evaluation on `llama3.2:latest` (`8/8` non-streaming workloads + streaming passed).

### Verified in M2
- PostgreSQL domain models & Alembic migration `0002_m2_workspace_domain`: `users`, `workspaces`, `workspace_members`, `projects`, `data_sources`, `documents` (UUID PKs, FKs, indexes, unique constraints, timestamps).
- Argon2id password hashing, JWT Bearer auth, rate-limited `/api/v1/auth/register` & `/api/v1/auth/login`, `/api/v1/auth/me`.
- Workspace-scoped, role-enforced CRUD APIs: `/api/v1/workspaces`, `/api/v1/projects`, `/api/v1/sources`, `/api/v1/documents`.
- Persistent Qdrant foundation (`QdrantStore`, `/api/v1/system/qdrant-health`) with mandatory `workspace_id` filtering, deterministic UUIDv5 point IDs, embedding model/dimension metadata, and dimension mismatch rejection.
- React + TypeScript + Vite + Zustand + TanStack Query M2 frontend (`LoginPage`, `RegisterPage`, `DashboardPage` with workspace/project/source/document management and live API health status).
- **31/31** backend `pytest` cases passed inside Docker against live PostgreSQL (`webmind_test`) and live Qdrant (`http://qdrant:6333`), **2/2** frontend Vitest cases + `tsc --noEmit` + `vite build` passed, and live Compose E2E flow persisted across `docker compose restart postgres`.

### Planned (M3–M8)
- M3: Asynchronous Playwright/BS4 crawling, Celery/Redis jobs, S3 raw storage, persistent Qdrant chunk indexing with local Sentence Transformers.
- M4: Hybrid retrieval (Dense + BM25 + RRF), local Cross-Encoder reranking, passage-level citations.
- M5: Grounded conversational research & streaming via `LLMProvider`.
- M6: LangGraph multi-source agentic research, contradiction detection, evidence verification.
- M7: Research reports, exports, Ragas + multi-model local benchmark suite.
- M8: Security hardening, OpenTelemetry, CI/CD, v1 retirement readiness.
