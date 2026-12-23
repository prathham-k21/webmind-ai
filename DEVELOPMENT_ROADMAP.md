# WebMind AI 2.0 — Development Roadmap (8 Weeks)

This roadmap defines the eight-milestone plan to evolve WebMind AI from the v1 Streamlit prototype into WebMind AI 2.0.

---

## Milestone 1 (Week 1): Repository Audit, Project Documentation and Backend Foundation
- **Objectives:** Audit the v1 repository, establish living engineering documentation and ADRs, scaffold the FastAPI modular monolith, configure PostgreSQL/SQLAlchemy/Alembic, scaffold the React + TypeScript + Vite frontend shell, and set up Docker Compose for local development.
- **Deliverables:**
  - Root documentation, ADRs (`docs/decisions/ADR-001` through `ADR-005`), testing & handover docs.
  - `backend/` FastAPI app with Pydantic settings (including `LLM_PROVIDER`, `OLLAMA_BASE_URL`, `LLM_MODEL`, generation params), structured logging, error handling, `/health` endpoint, SQLAlchemy session management, initial Alembic migration, persistence smoke model, and `LLMProvider` abstraction with `OllamaProvider` + hardware detection.
  - `frontend/` React + TS + Vite shell wired to FastAPI `/health`.
  - `docker-compose.yml` for frontend, backend, PostgreSQL, Redis, and Qdrant.
- **Acceptance Criteria:**
  - Existing v1 app remains intact and runnable.
  - Frontend and FastAPI backend start and communicate via `/health`.
  - PostgreSQL + Alembic migration succeeds and persists a test record across restart.
  - Docker Compose starts required services cleanly without committed secrets.
- **Dependencies:** None (baseline milestone).

---

## Milestone 2 (Week 2): Workspace Domain Model & Knowledge Base CRUD — VERIFIED
- **Objectives:** Introduce persistent users, auth, workspaces, projects, source URLs, document metadata, persistent Qdrant foundation, and REST APIs; expand React UI with Zustand, TanStack Query, auth pages, and workspace/project/source views.
- **Deliverables:**
  - SQLAlchemy models & Alembic migration `0002_m2_workspace_domain` for `users`, `workspaces`, `workspace_members`, `projects`, `data_sources`, and `documents`.
  - Argon2id + JWT authentication & rate-limited `/auth/register`, `/auth/login`, `/auth/me`.
  - Workspace-isolated, role-enforced FastAPI CRUD endpoints for `/workspaces`, `/projects`, `/sources`, and `/documents`.
  - Persistent `QdrantStore` foundation enforcing `workspace_id` filtering and embedding dimension/model metadata.
  - Frontend registration, login, and workspace/project/source dashboard views.
  - PostgreSQL + Qdrant integration tests, auth/isolation tests, and Vitest UI tests.
- **Acceptance Criteria:** Users can register/log in, create/retrieve workspaces and projects, register sources, persist across PostgreSQL restarts, isolate tenants across PostgreSQL & Qdrant, and operate with zero paid LLM API keys.
- **Dependencies:** M1.

---

## Milestone 3 (Week 3): Asynchronous Crawling & Ingestion Pipeline — VERIFIED
- **Objectives:** Implement Celery + Redis background workers, Playwright + BeautifulSoup extraction with SSRF protections, S3-compatible raw content archival, immutable document versioning, structure-aware chunking, local Sentence Transformers embeddings, persistent Qdrant chunk indexing, and transactional outbox reconciliation.
- **Deliverables:**
  - Alembic `0003_m3_ingestion_pipeline` adding `url_hash` deduplication indexes and `crawl_jobs`, `document_versions`, `document_chunks`, and `vector_cleanup_outbox` tables.
  - Worker `session_scope()` and Celery process init/shutdown engine disposal hooks.
  - Celery worker setup (`backend/app/workers/`) with Redis broker/backend and Compose `worker` service.
  - SSRF-safe crawler & HTML/Playwright extractor (`backend/app/ingestion/`) respecting robots.txt, sitemaps, depth/page/byte limits, and redirect checks.
  - S3-compatible object storage adapter (`backend/app/storage/`) + MinIO local service.
  - Structure-aware chunker, local Sentence Transformers provider (`backend/app/embeddings/`), Qdrant chunk indexing with stale-version cleanup, and `vector_cleanup_outbox` reconciliation.
  - Crawl job APIs, document version/chunk APIs, ingestion diagnostics, and React crawl monitor UI.
- **Acceptance Criteria:** Submitting URLs enqueues async jobs, stores raw snapshots in S3/MinIO, chunks and indexes content in persistent Qdrant via transactional outbox recovery, enforces workspace isolation & SSRF guards, and updates job status in PostgreSQL/UI across live services.
- **Dependencies:** M2.

---

## Milestone 4 (Week 4): Hybrid Retrieval & Grounded Answer Generation
- **M4.1 — Retrieval Foundation (`VERIFIED`):** Dense Qdrant retrieval + PostgreSQL corpus-wide BM25 (`0004_m4_hybrid_retrieval`) + active-version hydration & isolation.
- **M4.2 — Hybrid Retrieval Fusion (`VERIFIED`):** Deterministic Reciprocal Rank Fusion (RRF, default strategy) + retrieval diagnostics.
- **M4.3 — Optional Local Cross-Encoder Reranking (`VERIFIED`):** `LocalCrossEncoderReranker` implemented as an opt-in capability (`RERANKER_ENABLED=false` by default).
- **M4.4 — Grounded RAG Generation & Citation Handling (`VERIFIED`):** Grounded prompting wired to `LLMProvider` (local Ollama default), configurable insufficient-evidence refusal policy, and strict passage-level citation ID/coverage validation.
- **M4.5 — Question-Answering API & Lightweight Follow-Up Conversations (`VERIFIED`):** Authenticated workspace-scoped `/api/v1/ask` & `/api/v1/ask/stream` (SSE) endpoints with PostgreSQL `ResearchConversation`/`ResearchMessage` persistence (`0005_m4_conversations`) enforcing a 4-user-turn limit cleanly.
- **M4.6 — PDF Discovery, Download & Text Extraction (`VERIFIED`):** Reused existing URL normalization, SSRF redirect guards, MinIO archival, `DocumentVersion` / `DocumentChunk`, transactional outbox, and Hybrid RRF pipeline with `pypdf` page-aware extraction (`pdf_extractor.py`), `PDF_*` limits, `%PDF-` / HTML-disguise / scanned-PDF checks, and PDF `page_number`/`page_numbers` citation metadata.
- **Dependencies:** M3.

---

## Milestone 5 (Lean Product Track): React Research Interface & Report Export — VERIFIED
- **Objectives:** Deliver a clean, demonstrable end-to-end React research workspace UI (URL ingestion, Ask Q&A with clickable passage citations, follow-up questions) and structured research report generation + PDF export using existing infrastructure and local `LLMProvider`.
- **Implemented & Verified:** 6-section React research navigation (`Dashboard`, `Workspaces`, `Research Projects`, `Sources`, `Research Assistant`, `Reports`), SSE streaming client + inline/drawer PDF citation inspector, 4-turn limit UX, `ResearchReport` persistence (`0006_m5_research_reports`), `/api/v1/reports` + `/pdf` ReportLab exporter, active HTML/PDF metadata on `/api/v1/documents`, **104/104** live Docker tests (PostgreSQL + Qdrant + MiniLM + Cross-Encoder + ReportLab + live Ollama), **5/5** Vitest tests, and full live browser E2E walkthrough.
- **Dependencies:** M4.4–M4.6.

---

## Milestone 6 (Lean Product Track): Deployment Verification, E2E Testing & Portfolio Readiness — VERIFIED
- **Objectives:** Complete clean Docker image rebuilds, live Ollama container verification, end-to-end browser-to-LLM verification (`Discover -> Understand -> Deliver`), fix discovered UX/test defects, restore strict SSRF defaults + persistence checks, finalize `README.md` & documentation, preserve legacy v1, and confirm zero mandatory paid API dependencies.
- **Completed:** Rebuilt `backend`/`worker`/`frontend` with CPU PyTorch (`2.16.0+cpu`), native `pypdf 6.21.4` and `reportlab 5.2.0`; verified `host.docker.internal:11434` Ollama (`llama3.2:latest`); passed full Playwright Chromium browser E2E (`0` console/HTTP errors); fixed `m5_research.test.tsx` Vitest test isolation (`cleanup()` + `vi.unstubAllGlobals()`); verified `CRAWL_ALLOW_PRIVATE_NETWORKS=false` `422` SSRF protection + container restart persistence; passed **104/104** live Docker backend tests and portfolio `README.md`.
- **Dependencies:** M5.
