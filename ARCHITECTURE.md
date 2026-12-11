# WebMind AI 2.0 — System Architecture

## 1. Architectural Style

WebMind AI 2.0 follows a **modular monolith** architecture backed by purpose-built data stores and an asynchronous task queue. Services are cleanly separated by responsibility without introducing premature microservice overhead or Kubernetes complexity.

```
+-------------------------------------------------------------------+
|                        Frontend (React/TS)                        |
|          Vite + Tailwind + shadcn/ui + Zustand + TanStack         |
+---------------------------------+---------------------------------+
                                  | HTTP / REST (JSON)
                                  v
+-------------------------------------------------------------------+
|                      Backend API (FastAPI)                        |
|   Pydantic Settings | Structured Logging | Routers | Services     |
+--------+----------------+-----------------+---------------+-------+
         |                |                 |               |
         v                v                 v               v
+-------------+   +---------------+  +------------+  +--------------+
| PostgreSQL  |   |     Redis     |  |   Qdrant   |  |  S3 Storage  |
| (SQLAlchemy |   | (Broker/Cache)|  |  (Vectors) |  | (Raw/Exports)|
|  + Alembic) |   +-------+-------+  +-----+------+  +------+-------+
+-------------+           |                ^                ^
                          v                |                |
                  +-----------------------------------------+
                  |          Celery Workers (Planned M3+)   |
                  |  Playwright/BS4 | Embeddings | LangGraph|
                  +-----------------------------------------+
```

## 2. Component Responsibilities

### Frontend (`frontend/`)
- **Implemented (M1–M3):** React + TypeScript + Vite + Tailwind CSS + Zustand + TanStack Query + React Router application featuring authentication (`/login`, `/register`), protected workspace/project/source/document dashboard (`/`), crawl trigger + job progress monitoring panel with cancellation & document version browser, centralized Bearer-aware API client, and live backend `/api/v1/health` indicator.
- **Target Scope (M4–M8):** Grounded research chat with passage citation drawer, agentic trace viewer, and report exports (introducing shadcn/ui primitives as views expand).

### Backend (`backend/`)
- **Implemented (M1–M3):** FastAPI entry point, Pydantic `BaseSettings` configuration (requiring `DATABASE_URL` and `JWT_SECRET_KEY`), Argon2id + JWT auth & rate limiting, structured JSON logging, global exception handlers, CORS middleware, SQLAlchemy engine/session management (`session_scope()` + worker pool disposal), Alembic migrations (`0001`–`0003`), workspace/project/source/document/crawl-job CRUD with role-based tenant isolation & pagination, SHA-256 `url_hash` deduplication, SSRF-hardened static + Playwright crawling (`backend/app/ingestion/`), structure-aware chunking, S3-compatible object storage (`backend/app/storage/`), local Sentence Transformers embeddings (`backend/app/embeddings/`), persistent `QdrantStore` with transactional `vector_cleanup_outbox` reconciliation, Celery + Redis async worker tasks (`backend/app/workers/`), and `LLMProvider` (`backend/app/llm/`) with `OllamaProvider` and hardware capability detection.
- **Target Scope (M4–M8):** Hybrid retrieval, grounded generation, LangGraph agents, reports, and evaluation exposed as modular packages delegating long-running tasks to Celery. All RAG, citation, report, evaluation, and LangGraph modules interact strictly through `LLMProvider`.

### LLM & Embedding Abstraction Boundary
- **`LLMProvider` (`backend/app/llm/base.py`):** Defines `generate()`, `generate_stream()`, `health_check()`, and `get_available_models()` with standardized provider exceptions (`ModelNotInstalledError`, `ProviderUnavailableError`, `ProviderTimeoutError`, `QuotaExhaustedError`, `InferenceError`).
- **`OllamaProvider` (`backend/app/llm/ollama.py`):** Default local inference adapter communicating with Ollama's HTTP API (`OLLAMA_BASE_URL`), supporting configurable model names, `temperature`, `top_p`, `max_tokens`, `context_window`, streaming, and request timeouts.
- **Optional `FreeHostedProvider` Adapters:** Added only when a provider's free tier is verified without requiring payment methods; never auto-enabled and never used as a silent fallback to paid APIs.
- **Hardware Awareness (`backend/app/llm/hardware.py`):** Detects CUDA availability when PyTorch is present, safely falls back to CPU, and never forces model downloads during startup.
- **Local Embeddings & Reranking (M3–M4):** Uses local Sentence Transformers and local Cross-Encoder models by default. Vector collections record embedding model identity, version, and vector dimension in metadata and reject mixed-dimension writes.

### Background Workers (Implemented M3 Foundation)
- **Celery** connected to **Redis** (`backend/app/workers/`) executes asynchronous website crawling (`crawl_tasks.py`), document ingestion/chunking/embedding (`ingestion_tasks.py`), Qdrant vector sync (`vector_tasks.py`), and outbox reconciliation (`cleanup_tasks.py`) in a separate worker process without blocking FastAPI API threads.

## 3. Data Stores and Storage Boundaries

| Store | Responsibility |
|---|---|
| **PostgreSQL** | System of record for application state: workspaces, sources, `crawl_jobs`, `documents`, `document_versions`, `document_chunks`, `vector_cleanup_outbox`, and future conversations/messages/agent traces/reports. |
| **Qdrant** | Persistent vector index storing chunk embeddings and filterable payload metadata (`workspace_id`, `project_id`, `source_id`, `document_id`, `document_version_id`, `chunk_id`, `embedding_model`, `embedding_dimension`). |
| **Redis** | Celery message broker, task result backend, and health/diagnostics check target (future caching/rate limiting). |
| **S3-Compatible Storage** | Raw HTML/text extraction snapshots stored via `ObjectStorage` (`S3ObjectStorage` backed locally by MinIO) and referenced via `DocumentVersion.storage_key`; future report exports. |

## 4. Core Target Workflows (M3–M7)

1. **Ingestion Workflow (Implemented M3):** User registers source or triggers crawl -> API verifies project/workspace authorization + SSRF URL policy, creates `CrawlJob` in PostgreSQL, and dispatches Celery task -> Worker validates URLs/DNS/redirects again against SSRF rules, crawls statically (`StaticPageFetcher`) or via Chromium (`PlaywrightBrowserFetcher`), archives snapshot in S3/MinIO, creates immutable `DocumentVersion` on content-hash change, splits sections via `StructureAwareChunker`, persists `DocumentChunk` rows + `VectorCleanupOutbox` upsert/stale-delete events atomically in PostgreSQL, generates local Sentence Transformers embeddings, upserts/deletes vectors in Qdrant, and marks outbox events completed (with bounded retry backoff on Qdrant failure). See [INGESTION_PIPELINE.md](docs/INGESTION_PIPELINE.md).
2. **Hybrid RAG Workflow:** User query -> dense Qdrant search + sparse BM25 search -> Reciprocal Rank Fusion (RRF) -> Cross-Encoder reranking -> top passages injected into `LLMProvider` (local Ollama default) with strict citation instructions -> grounded answer + passage citations returned.
3. **Agentic Research Workflow:** LangGraph state machine plans sub-queries within strict step/token budgets, retrieves across workspace sources, runs claim-to-evidence verification & contradiction detection, and persists traceable evidence graphs.

## 5. Security Boundaries

- **Secrets Management:** Database credentials, JWT secrets, S3/MinIO keys, and optional v1 keys live exclusively in runtime environment variables or secret managers, never in source control.
- **Input & Network Boundaries:** All API inputs are validated via Pydantic schemas. URL ingestion enforces strict SSRF protection at both API and worker boundaries (HTTP/HTTPS only, blocking private/loopback/link-local/metadata IPs, DNS re-validation, manual redirect validation, timeouts, and response-size caps — see [CRAWLER_SECURITY.md](docs/CRAWLER_SECURITY.md)). Untrusted crawled content is never executed as instructions or secrets authority.
- **CORS:** Restricted to configured local development origins in M1 and explicit allowlists in production.

## 6. Migration Strategy from v1 to v2

WebMind AI v1 (`app.py`, `src/`) and WebMind AI 2.0 (`backend/`, `frontend/`) coexist cleanly in the repository:
1. **Phase 1 (M1):** Keep `app.py` and `src/` untouched and runnable via `streamlit run app.py` while standing up the v2 backend, PostgreSQL/Alembic, frontend shell, and Docker Compose.
2. **Phase 2 (M2–M4):** Gradually port and upgrade scraping, chunking, and retrieval logic into modular services under `backend/`, adding persistence, Playwright fallback, and hybrid search without breaking v1.
3. **Phase 3 (M5–M8):** Achieve full feature parity and superiority in v2, validate with Ragas/pytest evaluation suites, and deprecate v1 only after explicit milestone sign-off.
