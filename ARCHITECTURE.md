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
- **Implemented (M1–M2):** React + TypeScript + Vite + Tailwind CSS + Zustand + TanStack Query + React Router application featuring authentication (`/login`, `/register`), protected workspace/project/source dashboard (`/`), centralized Bearer-aware API client, and live backend `/api/v1/health` indicator.
- **Target Scope (M3–M8):** Ingestion job tracking, grounded research chat with passage citation drawer, agentic trace viewer, and report exports (introducing shadcn/ui primitives as views expand).

### Backend (`backend/`)
- **Implemented (M1–M2):** FastAPI entry point, Pydantic `BaseSettings` configuration (requiring `DATABASE_URL` and `JWT_SECRET_KEY`), Argon2id + JWT auth & rate limiting, structured JSON logging, global exception handlers, CORS middleware, SQLAlchemy engine/session management, Alembic migrations (`0001`–`0002`), workspace/project/source/document CRUD with role-based tenant isolation, persistent `QdrantStore` (`backend/app/vector_store/qdrant_store.py`), and `LLMProvider` (`backend/app/llm/`) with `OllamaProvider` and hardware capability detection.
- **Target Scope (M3–M8):** Asynchronous ingestion, hybrid retrieval, grounded generation, LangGraph agents, reports, and evaluation exposed as modular packages delegating long-running tasks to Celery. All RAG, citation, report, evaluation, and LangGraph modules interact strictly through `LLMProvider`.

### LLM & Embedding Abstraction Boundary
- **`LLMProvider` (`backend/app/llm/base.py`):** Defines `generate()`, `generate_stream()`, `health_check()`, and `get_available_models()` with standardized provider exceptions (`ModelNotInstalledError`, `ProviderUnavailableError`, `ProviderTimeoutError`, `QuotaExhaustedError`, `InferenceError`).
- **`OllamaProvider` (`backend/app/llm/ollama.py`):** Default local inference adapter communicating with Ollama's HTTP API (`OLLAMA_BASE_URL`), supporting configurable model names, `temperature`, `top_p`, `max_tokens`, `context_window`, streaming, and request timeouts.
- **Optional `FreeHostedProvider` Adapters:** Added only when a provider's free tier is verified without requiring payment methods; never auto-enabled and never used as a silent fallback to paid APIs.
- **Hardware Awareness (`backend/app/llm/hardware.py`):** Detects CUDA availability when PyTorch is present, safely falls back to CPU, and never forces model downloads during startup.
- **Local Embeddings & Reranking (M3–M4):** Uses local Sentence Transformers and local Cross-Encoder models by default. Vector collections record embedding model identity, version, and vector dimension in metadata and reject mixed-dimension writes.

### Background Workers (Planned M3+)
- **Celery** connected to **Redis** executes asynchronous website crawling (Playwright + BeautifulSoup), chunking, dense/sparse indexing, LangGraph research runs, and report exports without blocking API threads.

## 3. Data Stores and Storage Boundaries

| Store | Responsibility |
|---|---|
| **PostgreSQL** | System of record for application state: workspaces, sources, crawl jobs, document metadata, passage metadata, conversations, messages, agent traces, and reports. |
| **Qdrant** | Persistent vector index storing chunk embeddings and filterable payload metadata (`workspace_id`, `source_id`, `chunk_id`). |
| **Redis** | Celery message broker, task result backend, short-lived retrieval/rate-limit caching. |
| **S3-Compatible Storage** | Raw scraped HTML/text snapshots, extracted artifacts, and generated report exports (Markdown/PDF/JSON). |

## 4. Core Target Workflows (M3–M7)

1. **Ingestion Workflow:** User submits URL(s) -> API validates URL (SSRF-safe) and records job in PostgreSQL -> Celery worker fetches page via Playwright/BeautifulSoup -> raw snapshot saved to S3 -> text cleaned, chunked with offsets, embedded via Sentence Transformers, indexed in Qdrant + BM25 index -> PostgreSQL updated.
2. **Hybrid RAG Workflow:** User query -> dense Qdrant search + sparse BM25 search -> Reciprocal Rank Fusion (RRF) -> Cross-Encoder reranking -> top passages injected into configurable LLM provider (Gemini) with strict citation instructions -> grounded answer + passage citations returned.
3. **Agentic Research Workflow:** LangGraph state machine plans sub-queries within strict step/token budgets, retrieves across workspace sources, runs claim-to-evidence verification & contradiction detection, and persists traceable evidence graphs.

## 5. Security Boundaries

- **Secrets Management:** API keys (`GEMINI_API_KEY`), database credentials, and storage keys live exclusively in runtime environment variables or secret managers, never in source control.
- **Input & Network Boundaries:** All API inputs are validated via Pydantic schemas. URL ingestion must enforce strict scheme/host validation (SSRF protections hardened before production).
- **CORS:** Restricted to configured local development origins in M1 and explicit allowlists in production.

## 6. Migration Strategy from v1 to v2

WebMind AI v1 (`app.py`, `src/`) and WebMind AI 2.0 (`backend/`, `frontend/`) coexist cleanly in the repository:
1. **Phase 1 (M1):** Keep `app.py` and `src/` untouched and runnable via `streamlit run app.py` while standing up the v2 backend, PostgreSQL/Alembic, frontend shell, and Docker Compose.
2. **Phase 2 (M2–M4):** Gradually port and upgrade scraping, chunking, and retrieval logic into modular services under `backend/`, adding persistence, Playwright fallback, and hybrid search without breaking v1.
3. **Phase 3 (M5–M8):** Achieve full feature parity and superiority in v2, validate with Ragas/pytest evaluation suites, and deprecate v1 only after explicit milestone sign-off.
