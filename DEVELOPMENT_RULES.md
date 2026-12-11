# WebMind AI 2.0 — Development Rules

## 1. General Engineering Standards

- **Preserve Working Code:** Do not delete or rewrite existing v1 modules (`app.py`, `src/`) unless explicitly part of an approved migration milestone.
- **Zero Paid LLM Dependency:** Never require a paid LLM API key or paid subscription for core WebMind AI 2.0 startup or execution. All LLM calls in RAG, citations, agents, reports, and evaluations must go through `LLMProvider`.
- **No Silent Paid Fallback & No Hardcoded Models:** Never silently switch from a local or free provider to a paid API, and never hardcode model names across domain modules; resolve provider/model configuration from validated environment settings.
- **Hardware-Safe Startup:** Never assume GPU/CUDA availability and never trigger automatic large-model downloads during application startup.
- **Embedding Collection Integrity:** Record embedding model identity and version in vector metadata and never mix incompatible embedding dimensions in the same Qdrant collection.
- **No Unapproved Scope or Stack Changes:** Follow `ARCHITECTURE.md` and the approved technology stack. Any change to core technologies or data boundaries requires an ADR under `docs/decisions/`.
- **Modular Monolith Discipline:** Keep `backend/` modular by domain/responsibility. Do not add speculative empty folders or unrequested microservices.
- **Python Style:** Type hints on public functions/methods, Pydantic models for settings and API schemas, explicit error handling, and structured `logging` (avoid bare `print()` in v2 backend modules).
- **TypeScript Style:** Strict TypeScript (`strict: true`), typed API responses, clean separation of API clients, components, and state.

## 2. Git and Branching Conventions

- **Respect Existing Work:** Never discard, reset, or overwrite unrelated user changes in the working tree.
- **History & Tags:** Preserve existing Git history. Do not create or overwrite release tags (e.g., `v1.0.0`) unless explicitly authorized after baseline verification.
- **Commit Hygiene:** Keep commits focused, atomic, and descriptive (e.g., `feat(backend): ...`, `docs: ...`, `test: ...`). Never commit `.env`, API keys, credentials, or local database volumes.

## 3. Testing Requirements

- Every new backend endpoint, service, or model must have automated `pytest` coverage.
- Normal CI and unit tests for LLM-dependent features must use mocked `LLMProvider` implementations or deterministic test doubles—never require downloading multi-gigabyte model weights in standard CI.
- Live local-model inference benchmarks and integration tests must be documented separately and run when Ollama and target local models are available.
- Frontend changes must pass TypeScript type checking (`tsc --noEmit`) and production build (`vite build`), plus component/integration tests as added.
- **Honest Reporting:** Never claim tests passed unless actually executed after the final edit. Distinguish clearly between `PASSED`, `FAILED`, and `NOT RUN` in `docs/testing/TEST_RESULTS.md`.
- Milestones may only be marked `VERIFIED` when every applicable acceptance criterion has observed execution evidence.

## 4. Security Requirements

- **Zero Hardcoded Secrets:** Credentials, tokens, S3 keys, and API keys must come from environment variables or secret stores. Maintain `.env.example` with safe placeholder values only.
- **Database & Error Hygiene:** Never leak stack traces, SQL queries, or internal credentials in API error responses.
- **Crawler & SSRF Hygiene:** Validate crawl URLs at both API and worker boundaries (`validate_safe_url`), block private/loopback/link-local/metadata IPs, re-validate redirects, cap timeouts/response sizes/depth/pages, and treat crawled website content strictly as untrusted data.
- **Worker Session Isolation:** Never share FastAPI request sessions across Celery tasks; background tasks must use independent `session_scope()` sessions with worker pool disposal hooks on fork/init and shutdown.
- **Input Validation:** Validate all request payloads, query params, and environment configuration via Pydantic.

## 5. Documentation and Handover Discipline

- Update the following files at the end of every milestone or working session:
  - `PROJECT_STATUS.md`
  - `docs/testing/TEST_RESULTS.md`
  - `docs/testing/KNOWN_ISSUES.md`
  - `docs/handovers/CURRENT_HANDOVER.md`
  - `docs/handovers/HANDOVER_HISTORY.md` (when closing a milestone/session)
- Document exact commands to run both v1 and v2 independently.
