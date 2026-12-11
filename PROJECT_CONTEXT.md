# WebMind AI 2.0 — Project Context

## 1. Product Vision and Positioning

**Project:** WebMind AI 2.0  
**Repository:** `prathham-k21/webmind-ai` (Git remote `origin`: `https://github.com/prathham-k21/webmind-ai.git`, branch `main`)  
**Current Baseline:** WebMind AI v1 — Streamlit-based Universal Web RAG prototype (`app.py`, `src/`).

WebMind AI 2.0 transforms the v1 single-session URL-to-chat prototype into an **AI-powered Web Research and Knowledge Intelligence Platform**. Instead of ephemeral, single-user in-memory scraping, WebMind AI 2.0 provides persistent, workspace-scoped knowledge bases, hybrid retrieval with reranking and passage-level citations, controlled multi-source agentic research, contradiction/evidence verification, exportable research reports, and production-grade evaluation and observability.

## 2. Core Problems Being Solved

WebMind AI v1 proved the core URL-to-RAG concept, but has structural limitations that prevent serious research workflows:

1. **Ephemeral state:** Qdrant runs purely in `:memory:` inside Streamlit session state; all indexed knowledge vanishes on restart or reset.
2. **Shallow ingestion:** `requests` + `BeautifulSoup` cannot render JavaScript-heavy sites (`playwright` is listed in `requirements.txt` but unused in `src/scraper.py`), and there is no recursive crawling, job queue, or incremental re-indexing.
3. **Naive retrieval:** Dense-only top-5 vector search without sparse/keyword matching (BM25), Reciprocal Rank Fusion (RRF), or Cross-Encoder reranking leads to missed exact terms and weak citation granularity.
4. **No workspace or source governance:** URLs cannot be organized into persistent workspaces, audited at the passage level, or verified across conflicting sources.
5. **Monolithic UI/backend coupling:** Streamlit mixes UI rendering, scraping, embedding, and LLM calls into a single synchronous request cycle.

## 3. Target Users and Capabilities

### Target Users

- **Technical Researchers & Analysts:** Synthesizing documentation, specs, reports, and articles across multiple domains with verifiable passage citations.
- **Product & Strategy Teams:** Comparing competitor pages, market research, and technical literature while flagging conflicting claims.
- **AI/Knowledge Engineers:** Managing structured workspaces with reproducible RAG evaluation and observable pipelines.

### Target Capabilities (Full 2.0 Platform)

- Intelligent website crawling and asynchronous ingestion.
- Persistent workspace-based knowledge management.
- Hybrid RAG with dense embeddings + BM25 sparse retrieval + RRF fusion.
- Cross-Encoder reranking and passage-level citations.
- Grounded conversational research.
- Controlled agentic multi-source research (LangGraph).
- Contradiction detection and evidence verification.
- Research reports and structured exports.
- Automated evaluation (Ragas, pytest), security hardening, and OpenTelemetry observability.

## 4. Approved Technology Stack

| Layer | Approved Technology |
| --- | --- |
| Frontend | React, TypeScript, Vite |
| UI & Styling | Tailwind CSS, shadcn/ui |
| Frontend State | Zustand, TanStack Query |
| Backend API | Python, FastAPI |
| Validation | Pydantic |
| ORM & Migrations | SQLAlchemy, Alembic |
| Relational DB | PostgreSQL |
| Vector DB | Qdrant |
| Cache & Broker | Redis |
| Background Jobs | Celery |
| Web Scraping | Playwright, BeautifulSoup |
| Embeddings | Sentence Transformers (local default) |
| Retrieval & Reranking | Dense + BM25 + RRF, Cross-Encoder (local default) |
| LLM Provider | Provider-agnostic `LLMProvider`: Ollama (local default) + optional verified free hosted adapters |
| Agent Orchestration | LangGraph |
| Evaluation & Testing | Ragas, pytest |
| Monitoring | OpenTelemetry |
| Object Storage | S3-compatible storage |
| Deployment & CI/CD | Docker, Docker Compose, GitHub Actions |

## 5. Constraints and Non-Negotiable Decisions

1. **Modular Monolith First:** The backend is structured as a clean modular monolith inside `backend/`. Do not introduce Kubernetes or unnecessary microservices.
2. **Strict Stack Adherence:** Do not introduce unapproved technologies or swap core stack components without explicit approval and an updated ADR.
3. **v1 Preservation During Transition:** The existing Streamlit v1 application (`app.py`, `src/`) must remain intact and runnable independently while v2 is built alongside it.
4. **Security by Default:** Never commit secrets, API keys, or `.env` files. Configuration must be environment-driven and validated at startup.
5. **Zero Paid LLM Dependency:** WebMind AI 2.0 must start and execute its core RAG and research workflows using local models (Ollama) with zero mandatory paid API keys or subscriptions. Optional free hosted adapters may only be enabled explicitly and must never silently fall back to paid tiers.
6. **Local-First Embeddings & Hardware Awareness:** Embeddings and Cross-Encoder rerankers default to local execution with CPU fallback and never assume specific GPUs/VRAM or auto-download large models at startup.
7. **Evidence-Based Progress:** Features may only be marked verified after real execution and passing tests.
