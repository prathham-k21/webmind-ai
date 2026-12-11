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

## Milestone 3 (Week 3): Asynchronous Crawling & Ingestion Pipeline — IN PROGRESS (Code & Unit Suite Complete; Live Container Gate Pending Docker Desktop)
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

## Milestone 4 (Week 4): Hybrid Retrieval, Reranking & Passage Citations
- **Objectives:** Upgrade naive dense retrieval to Hybrid RAG (Dense + BM25 + RRF), integrate Cross-Encoder reranking, and attach passage-level offsets/citations.
- **Deliverables:**
  - BM25 sparse indexing/scoring combined with Qdrant dense search via Reciprocal Rank Fusion (RRF).
  - Local Cross-Encoder reranker service with CPU fallback and CUDA detection.
  - Passage schema storing source URL, title, chunk index, character spans, and relevance scores.
  - Retrieval unit/integration tests verifying hybrid ranking and citation payloads.
- **Acceptance Criteria:** Retrieval returns fused, reranked passages with deterministic source citations.
- **Dependencies:** M3.

---

## Milestone 5 (Week 5): Grounded Conversational Research & Provider Abstraction
- **Objectives:** Build persistent conversational threads, streaming/structured answers via `LLMProvider` (local Ollama default + optional verified free hosted adapters), and inline citation rendering in the React UI.
- **Deliverables:**
  - RAG generation & streaming wired strictly to `LLMProvider` (`generate()` / `generate_stream()`) with zero paid key requirement.
  - Conversation & message persistence models + endpoints.
  - Grounded prompting enforcing passage-level `[citation]` markers and refusal on insufficient evidence.
  - Frontend chat workspace with interactive citation inspector.
- **Acceptance Criteria:** Multi-turn conversations persist in PostgreSQL, cite exact retrieved passages, and gracefully handle insufficient context or provider errors.
- **Dependencies:** M4.

---

## Milestone 6 (Week 6): Controlled Agentic Multi-Source Research & Verification
- **Objectives:** Implement LangGraph-orchestrated multi-step research workflows with budget/step guardrails, cross-source contradiction detection, and evidence verification.
- **Deliverables:**
  - LangGraph research state machine (plan -> retrieve/crawl -> synthesize -> verify).
  - Contradiction detection & claim-to-evidence verification pass.
  - Execution trace storage and UI progress/trace panel.
- **Acceptance Criteria:** Agent executes bounded multi-source queries, flags conflicting claims across sources, and links every claim to verified evidence.
- **Dependencies:** M5.

---

## Milestone 7 (Week 7): Research Reports, Exports & Automated Evaluation
- **Objectives:** Generate structured research reports with export formats (Markdown, JSON, PDF/HTML) and establish Ragas + pytest evaluation gates.
- **Deliverables:**
  - Report builder & export endpoints (stored in S3-compatible storage).
  - Ragas evaluation suite (faithfulness, answer relevance, context precision/recall) wired to `LLMProvider` plus local compact/quantized model benchmark suite covering factual QA, multi-doc synthesis, citations, contradiction handling, insufficient evidence, long-context, JSON output, and agentic planning.
  - Frontend report viewer and download controls.
- **Acceptance Criteria:** Users can generate and export cited research reports; evaluation suite runs reproducibly and reports baseline metrics.
- **Dependencies:** M6.

---

## Milestone 8 (Week 8): Security Hardening, Observability, CI/CD & v1 Deprecation Plan
- **Objectives:** Add authentication/authorization, rate limiting, SSRF protections, OpenTelemetry tracing/metrics, GitHub Actions CI/CD, and finalize v1->v2 migration documentation.
- **Deliverables:**
  - Auth/RBAC or workspace access controls + SSRF/URL validation hardening.
  - OpenTelemetry instrumentation across FastAPI, Celery, PostgreSQL, Redis, and Qdrant.
  - GitHub Actions workflow running lint, typecheck, pytest, and frontend build.
  - Production Docker Compose hardening and v1 retirement checklist.
- **Acceptance Criteria:** CI pipeline passes end-to-end; telemetry emits traces/metrics; security checks pass; release readiness verified.
- **Dependencies:** M7.
