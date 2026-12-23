# WebMind AI

**Local-First Web Research & Knowledge Intelligence Platform** — Crawl websites and linked PDFs into persistent tenant-isolated knowledge bases, ask citation-backed research questions with Hybrid Retrieval (Dense + BM25 + RRF) and local Ollama inference, and export structured grounded reports to PDF with **zero mandatory paid LLM API keys**.

---

## Key Capabilities (`Discover → Understand → Deliver`)

### 1. Discover (Async Crawling & Ingestion)

- **Workspace & Project Isolation:** Multi-tenant workspaces, role-based membership, and research projects backed by PostgreSQL + SQLAlchemy 2.x + Alembic (`0006_m5_research_reports`).
- **SSRF-Hardened Crawler:** Async Celery + Redis pipeline supporting single-URL and domain crawls (`robots.txt`, `sitemap.xml`, depth/page/byte limits, manual redirect validation, blocking localhost/private/metadata IPs by default via `CRAWL_ALLOW_PRIVATE_NETWORKS=false`).
- **HTML & JS SPA Extraction:** BeautifulSoup static HTML parser paired with headless Chromium (`Playwright`) fallback for JavaScript-rendered pages.
- **PDF Discovery, Upload & Page-Aware Extraction:** Discovers linked `.pdf` URLs (`application/pdf`), supports direct **Local PDF Upload** (`POST /api/v1/sources/upload-pdf` in the Sources UI for local `file:///` documents), enforces `%PDF-` signature validation, size/page/character caps (`pypdf`, surfacing `Truncated at 200p` indicators when capped), and refuses encrypted, corrupted, or zero-text scanned PDFs without adding OCR bloat.
- **Immutable Versioning & Outbox Cleanup:** Stores raw HTML/PDF snapshots in S3-compatible MinIO, deduplicates unchanged content by SHA-256 hash, creates incremental `DocumentVersion` records on edits, and reconciles stale Qdrant vectors cleanly via PostgreSQL `vector_cleanup_outbox`.

### 2. Understand (Hybrid Retrieval & Grounded RAG)

- **Hybrid Retrieval Foundation (`M4.1–M4.2`):** Combines 384-dimensional local dense vectors (`sentence-transformers/all-MiniLM-L6-v2` in Qdrant `v1.13.4`) with PostgreSQL corpus-wide sparse **BM25** (`search_vector` GIN pre-filter + exact corpus `N`, `avgdl`, `df(t)` scoring) via **Reciprocal Rank Fusion** (`k=60`).
- **Optional Local Cross-Encoder (`M4.3`):** Supports `cross-encoder/ms-marco-MiniLM-L-6-v2` reranking behind `RERANKER_ENABLED` (`false` by default under the lean retrieval benchmark).
- **Grounded Generation & Citations (`M4.4`):** Provider-abstracted `LLMProvider` defaulting to local **Ollama** (`llama3.2:latest`), with strict 1-based inline citation validation (`[1]`, `[2]`), PDF page metadata (`page_number` / `page_numbers`), clickable source inspection, and deterministic insufficient-evidence refusal.
- **Unlimited Follow-Up Conversations (`M4.5+`):** PostgreSQL-persisted research conversations (`POST /api/v1/ask`, SSE `POST /api/v1/ask/stream`, and `GET /api/v1/ask/conversations/{id}`) with no arbitrary user turn limit, context-dependency gating (`_question_depends_on_history`), bounded recent LLM history (`RAG_MAX_HISTORY_TURNS=6`, `RAG_MAX_HISTORY_CHARS=1600`), fresh hybrid retrieval per turn, and automatic UI restoration across browser refreshes (`F5`).

### 3. Deliver (React Research UI & PDF Report Export)

- **Research Interface (`M5`):** React 19 + TypeScript + Vite + Tailwind CSS + Zustand + TanStack Query workspace covering Dashboard, Workspaces, Research Projects, Sources & Crawl Monitor, Research Assistant (live SSE streaming + Citation Inspector), and Reports.
- **Structured Report Export (`M5`):** Synthesizes grounded 10-section research reports (`POST /api/v1/reports`) and exports formatted multi-page PDFs with page numbers, UTC timestamps, and reference links via ReportLab (`GET /api/v1/reports/{id}/pdf`).

---

## Tech Stack (Local-First, Modular Monolith)

| Layer | Technology |
| --- | --- |
| Frontend | React 19, TypeScript, Vite 6, Tailwind CSS, Zustand, TanStack Query |
| Backend API | Python 3.12, FastAPI, Pydantic Settings, SQLAlchemy 2.x, Alembic |
| Relational DB | PostgreSQL 16 (with `tsvector` GIN index + transactional outbox) |
| Vector Store | Qdrant (`v1.13.4`, workspace-scoped payload indexes, `384`-dim cosine) |
| Queue & Broker | Celery + Redis 7 |
| Object Storage | MinIO (S3-compatible raw HTML & PDF snapshots) |
| Crawling & Parsing | Playwright (Chromium), BeautifulSoup4, `pypdf`, ReportLab |
| Embeddings & LLM | `sentence-transformers/all-MiniLM-L6-v2` (local CPU/CUDA), **Ollama** (`llama3.2:latest` default, zero paid API keys) |

---

## Architecture Overview

```text
React Frontend (:5173)
   │  REST + SSE (/api/v1/auth, /workspaces, /projects, /sources, /crawl-jobs, /documents, /ask, /reports)
   ▼
FastAPI Modular Monolith (:8000) ───────────► Host / Local Ollama (:11434)
   │                                            (llama3.2:latest, streaming)
   ├──► PostgreSQL 16 (:5432)  [Auth, Tenants, Versions, Chunks + BM25 GIN, Outbox, Reports]
   ├──► Qdrant (:6333)         [384-dim Chunk Vectors + Workspace Isolation]
   ├──► MinIO (:9000)          [Raw HTML & PDF Snapshots]
   └──► Redis (:6379) ──► Celery Worker (`webmind-worker`)
                             └── SSRF Policy -> Requests / Playwright -> PDF/HTML Parser -> Chunker -> MiniLM Embeddings -> Qdrant/MinIO + Outbox
```

---

## End-to-End User Workflow

1. Register / Sign in (`Argon2id` + `JWT`).
2. Create a **Workspace** and **Research Project**.
3. Register website URLs on **Sources** (`Single URL` or `Domain Crawl` with configurable depth and page limit) or **Upload Local PDF** files (`upload://local/<filename>`) directly from your computer.
4. Click **Start Crawl** for URL sources, monitor job progress (`Queued` → `Discovering` → `Extracting` → `Indexing` → `Completed`), and inspect indexed **HTML** and **PDF** (`v1 · application/pdf · N pages`) document versions and passages.
5. Open **Research Assistant**, ask research questions (SSE streaming enabled), click inline `[1]`/`[2]` citation chips to inspect source excerpts and PDF page numbers, continue follow-up questions freely across as many turns as needed (conversations persist across page reloads), or click **New Conversation** to reset.
6. Open **Reports**, enter a Research Objective, generate a grounded structured report, and click **Export PDF** (`webmind-report.pdf`).

---

## Quick Start with Docker Compose (Recommended)

### Prerequisites

- Docker Desktop / Docker Engine with Compose v2 (`docker compose`)
- [Ollama](https://ollama.com/) installed locally with at least one chat model pulled (`ollama pull llama3.2:latest`)

### Setup & Launch

1. **Clone the canonical repository:**

   ```bash
   git clone https://github.com/prathham-k21/webmind-ai.git
   cd webmind-ai
   ```

2. **Create `.env` from `.env.example`:**

   ```bash
   cp .env.example .env
   ```

   Configure strong local values for `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `MINIO_ROOT_USER`, and `MINIO_ROOT_PASSWORD`. No paid OpenAI, Anthropic, or Gemini API key is required for WebMind AI 2.0.
3. **Ensure Ollama is running on the host:**

   ```bash
   ollama serve
   ollama pull llama3.2:latest
   ```

   By default inside Docker, `docker-compose.yml` configures `DOCKER_OLLAMA_BASE_URL=http://host.docker.internal:11434` (`extra_hosts: host.docker.internal:host-gateway`).
4. **Build and start all services (`postgres`, `redis`, `qdrant`, `minio`, `backend`, `worker`, `frontend`):**

   ```bash
   docker compose up --build -d
   ```

5. **Verify health endpoints:**
   - Frontend Research UI: `http://localhost:5173`
   - FastAPI Swagger Docs: `http://localhost:8000/docs`
   - API + PostgreSQL Health: `http://localhost:8000/api/v1/health`
   - Local LLM Health: `http://localhost:8000/api/v1/system/llm-health`
   - Ingestion Pipeline Health (DB, Redis, Celery worker, Qdrant, MinIO, MiniLM): `http://localhost:8000/api/v1/system/ingestion-health`
   - MinIO Console: `http://localhost:9001`

---

## Key Environment Variables (`.env.example`)

| Variable | Default / Example | Purpose |
| --- | --- | --- |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | `webmind` | PostgreSQL connection credentials |
| `JWT_SECRET_KEY` | `<32+ char local secret>` | Signing key for JWT auth tokens |
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`, `S3_BUCKET_NAME` | `webmind-raw-snapshots` | S3-compatible raw crawl archival |
| `LLM_PROVIDER`, `LLM_MODEL` | `ollama`, `llama3.2:latest` | Local LLM backend (no paid keys required) |
| `OLLAMA_BASE_URL` / `DOCKER_OLLAMA_BASE_URL` | `http://localhost:11434` / `http://host.docker.internal:11434` | Host vs Docker Ollama endpoint |
| `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION` | `sentence-transformers/all-MiniLM-L6-v2`, `384` | Local dense embedding model |
| `RERANKER_ENABLED` | `false` | Optional Cross-Encoder reranking toggle |
| `CRAWL_ALLOW_PRIVATE_NETWORKS` | `false` | Blocks localhost/private/metadata SSRF targets (`422`) |
| `PDF_DOWNLOAD_ENABLED`, `PDF_MAX_PAGES` | `true`, `200` | Linked/uploaded PDF ingestion & page caps |
| `RAG_MAX_HISTORY_TURNS`, `ASK_RATE_LIMIT_PER_MINUTE` | `6`, `60` | Bounded recent conversation window & per-user Ask rate limit |

---

## Running Locally Without Docker (Dev Mode)

- **Ollama:** `ollama serve` (ensure `OLLAMA_BASE_URL=http://localhost:11434` and `llama3.2:latest` is pulled).
- **Backend API** (against running PostgreSQL, Redis, Qdrant, MinIO):

  ```bash
  cd backend
  pip install -r requirements.txt
  playwright install chromium
  alembic upgrade head
  uvicorn app.main:app --reload --port 8000
  ```

- **Celery Worker** (separate terminal in `backend/`):

  ```bash
  cd backend
  celery -A app.workers.celery_app.celery_app worker --loglevel=info -Q default,crawl,ingestion,vectors,cleanup
  ```

- **Frontend UI:**

  ```bash
  cd frontend
  npm install
  npm run dev
  ```

---

## Running Automated Tests

- **Live Docker Backend Integration Suite (PostgreSQL + Qdrant + MiniLM + Cross-Encoder + Ollama):**

  ```bash
  # Using an isolated test DB (never run destructive test suites against your dev database)
  docker compose exec -T backend sh -c "TEST_DATABASE_URL=.../webmind_test TEST_QDRANT_URL=http://qdrant:6333 RUN_REAL_EMBEDDING_TESTS=1 RUN_REAL_RERANKER_TESTS=1 RUN_REAL_LLM_TESTS=1 pytest tests -v"
  ```

- **Host Unit & API Suite:** `python -m pytest backend/tests -q`
- **Frontend Checks:** `npm --prefix frontend run typecheck && npm --prefix frontend test -- --run && npm --prefix frontend run build`

---

## Controlled E2E Demo Scenario (Verified on M6)

For repeatable offline demonstrations without crawling third-party sites:

1. Serve a controlled local static HTML + 2-page PDF portal (or any public documentation site). If testing locally via `http://host.docker.internal:<port>/`, set `CRAWL_ALLOW_PRIVATE_NETWORKS=true` only for the local test session and immediately restore `CRAWL_ALLOW_PRIVATE_NETWORKS=false` afterwards.
2. In `http://localhost:5173`, register a user, create a Workspace and Research Project, select `Domain Crawl` (`Depth=1`, `Max pages=10`), register the portal URL, and click **Start Crawl** (verifying HTML + PDF ingestion with page-numbered passages).
3. On **Research Assistant**, ask benchmark/architecture questions (`Citations Validated`, clickable `[1]`/`[2]` PDF page chips), verify follow-ups, topic switches, and unanswerable `Insufficient Evidence` refusals across 10+ continuous turns (or test **New Conversation** reset).
4. On **Reports**, synthesize a grounded report (`WebMind Hybrid Retrieval Benchmarks and Architecture`) and click **Export PDF** to download `webmind-report.pdf`.

---

## Known Limitations

- **Container User (`uid=0`):** Development Docker containers currently run as `root` (Celery emits its root-user warning; non-root hardening is queued for production hardening).
- **SSRF DNS Rebinding TOCTOU:** `validate_safe_url()` validates URLs, private IP ranges, DNS answers, redirects, and Playwright subrequests, but `urllib3`/Chromium do not socket-pin DNS connections (requires an egress proxy/network firewall in multi-tenant production).
- **No OCR for Scanned PDFs:** Image-only PDFs with zero extractable text return `pdf_scanned_no_text` cleanly by design.
- **CPU Inference Latency:** Running `llama3.2:latest` and `all-MiniLM-L6-v2` on CPU keeps local usage 100% free, with first-token/report synthesis latency dependent on host CPU/RAM.

---

## WebMind AI v1 (Legacy Streamlit Prototype — Preserved)

The original single-page Streamlit RAG prototype (`app.py`, `src/`) remains intact and independently runnable alongside v2:

```bash
pip install -r requirements.txt
# Set GEMINI_API_KEY in .env for v1 only
streamlit run app.py
```

- Live v1 Demo: **[Streamlit Community Cloud](https://webmind-ai-lybsngfxqia8ayrp294mmn.streamlit.app)**

## License

Open-source for educational, research, and portfolio use.
