# Current Handover

**Completed Milestones:** M1 (`VERIFIED`), M2 (`VERIFIED`), M2 DB Audit (`COMPLETED`), M3 (`VERIFIED`), M4.1 (`VERIFIED`), M4.2 (`VERIFIED`), M4.3 (`VERIFIED` opt-in, `RERANKER_ENABLED=false`), M4.4 (`VERIFIED`), M4.5 (`VERIFIED`), **M4.6 — PDF Discovery, Bounded SSRF-Safe Download & Text Extraction (`VERIFIED`)**  
**Active Strategy:** Lean Product-First Development (`Discover -> Understand -> Deliver`)  
**Repository:** `https://github.com/prathham-k21/webmind-ai.git` (`main`, M4.1–M4.6 committed onto `main`)

## 1. Completed Work (2026-12-23 — M4.6 PDF Ingestion Integration)

- **Configuration & Pure-Python PDF Dependency (`backend/requirements.txt`, `backend/app/core/config.py`, `.env.example`):**
  - Added `pypdf>=5.0.0,<7.0.0` and validated `PDF_DOWNLOAD_ENABLED`, `PDF_MAX_DOWNLOAD_BYTES` (`20971520`), `PDF_DOWNLOAD_TIMEOUT_SECONDS` (`30.0`), `PDF_MAX_PAGES` (`200`), `PDF_MAX_EXTRACTED_CHARS` (`2000000`), and `PDF_MAX_PER_CRAWL` (`20`).
- **SSRF-Safe Bounded PDF Fetch, Extraction & Crawl Integration (`backend/app/ingestion/pdf_extractor.py`, `crawler_policy.py`, `scraper.py`, `crawler.py`, `parser.py`, `chunker.py`, `services/ingestion_service.py`, `workers/crawl_tasks.py`):**
  - Enabled `application/pdf` / `application/x-pdf` (plus `.pdf` path hints) through existing URL normalization, SSRF/redirect checks, robots/depth/page caps, streaming byte caps, `%PDF-` signature validation, HTML-disguised-as-PDF rejection (`pdf_disguised_html`), encrypted/corrupted/scanned-PDF refusal (`pdf_scanned_no_text`), Playwright bypass for binary PDFs, page-numbered `ParsedSection.page_number` chunking (`DocumentChunk.chunk_metadata`), MinIO `.pdf` archival, unchanged deduplication, v2 versioning, and outbox/Qdrant/MinIO deletion cleanup with **zero database migration needed** (`0005_m4_conversations (head)`).
- **PDF Citation Page Metadata (`backend/app/rag/citations.py`, `rag/service.py`, `schemas/ask.py`, `api/routes/ask.py`):**
  - Added optional `page_number` / `page_numbers` fields to `CitationItem` and `CitationResponse` (populated from `chunk_metadata` for PDF chunks, `None` / `[]` for HTML chunks) and optional `page="..."` attribute in `<evidence>` prompt blocks.
- **Verification (`backend/tests/test_pdf_ingestion.py`):**
  - **Docker Live Suite (`webmind_test` Postgres + Qdrant + MiniLM + Cross-Encoder):** **101 passed, 0 failed, 1 skipped** (`44.18s`).
  - **Host SQLite Suite:** **96 passed, 0 failed, 6 skipped** (`37.65s`).
  - **Alembic & Regressions:** `0005_m4_conversations (head)`, frontend `tsc --noEmit`, Vitest (`2/2`, `293ms`), `vite build` (`894ms`), and v1 `py_compile` all passed.

## 2. Exact Next Task (Awaiting Explicit Authorization)

1. Rebuild `backend` and `worker` Docker Compose images before live worker/API runs so `pypdf>=5.0.0,<7.0.0` installs into the containers and Alembic upgrades `webmind` through `0005_m4_conversations`.
2. Wait for explicit authorization before beginning **M5 — React Research Interface & Structured Report Export**.
