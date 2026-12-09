# ADR-001: Approved Technology Stack & Modular Monolith

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

WebMind AI v1 was built as a single-process Streamlit application combining UI, web scraping, chunking, in-memory vector search, and Gemini prompting. Moving to WebMind AI 2.0 requires persistent storage, asynchronous crawling, hybrid retrieval, agentic workflows, and a modern interactive research UI without over-engineering infrastructure prematurely.

## Decision

Adopt a **modular monolith** architecture using the approved WebMind AI 2.0 stack:
- **Frontend:** React, TypeScript, Vite, Tailwind CSS, shadcn/ui, Zustand, TanStack Query.
- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy, Alembic.
- **Data & Async:** PostgreSQL, Qdrant, Redis, Celery, S3-compatible object storage.
- **AI & Retrieval:** Playwright, BeautifulSoup, Sentence Transformers, Dense + BM25 + RRF, Cross-Encoder, Google Gemini (configurable provider), LangGraph.
- **Quality & Ops:** Ragas, pytest, OpenTelemetry, Docker, Docker Compose, GitHub Actions.

Do not introduce Kubernetes or separate microservices at this stage.

## Rationale

- Decouples the interactive UI from API and background worker execution while keeping backend domain modules in one deployable codebase.
- Preserves Python AI/ML ecosystem compatibility (`sentence-transformers`, `qdrant-client`, `google-genai`, `langgraph`, `ragas`) with FastAPI's async/OpenAPI strengths.
- Keeps local development and CI reproducible via Docker Compose.

## Consequences

- `frontend/` and `backend/` are developed as distinct applications alongside the preserved v1 Streamlit files (`app.py`, `src/`).
- Module boundaries inside `backend/` must stay clean so future extraction into services remains possible if scale demands it.
