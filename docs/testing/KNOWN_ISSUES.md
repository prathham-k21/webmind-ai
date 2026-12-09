# WebMind AI 2.0 — Known Issues & Technical Limitations

**Last Updated:** 2026-12-09

## 1. Existing WebMind AI v1 Issues & Limitations

1. **Ephemeral In-Memory Qdrant (`src/vector_db.py`):** `QdrantClient(":memory:")` loses all indexed embeddings on restart or reset.
2. **Playwright Unused (`src/scraper.py`):** `WebMindScraper.fetch_page` only uses `requests.get`, failing on JS-rendered SPAs.
3. **Dense-Only Top-5 Retrieval (`src/engine.py`):** Lacks BM25, RRF fusion, Cross-Encoder reranking, and passage-level citations.
4. **Paid Cloud API Coupling (`src/engine.py`):** v1 relies directly on `google-genai` (`GEMINI_API_KEY`) rather than WebMind AI 2.0's local-first `LLMProvider`.
5. **No Automated Test Suite & Print Logging:** Baseline repo had zero `pytest` tests and used `print()` instead of `logging`.

## 2. M1/M2 Technical Observations & Minor Warnings

1. **In-Memory Auth Rate Limiter (`backend/app/core/security.py`):** Current sliding-window rate limiter is per-process in-memory; sufficient for single-instance modular monolith in M2, planned to be backed by Redis in M8 hardening.
2. **Qdrant Client vs Server Minor Version Warning:** Inside Docker, `qdrant-client 1.20.0` emits a minor version mismatch warning against `qdrant/qdrant:v1.13.4` (`Qdrant client version 1.20.0 is incompatible with server version 1.13.4`); all operations passed, and aligning versions is recommended in M3.
3. **Starlette `HTTP_422_UNPROCESSABLE_ENTITY` Deprecation Warning:** Emitted in tests by newer Starlette (`>=1.0`) when referencing `HTTP_422_UNPROCESSABLE_ENTITY` instead of `HTTP_422_UNPROCESSABLE_CONTENT`.
4. **Cold-Start Latency on 4 GB VRAM:** Measured cold model load of `llama3.2:latest` at `num_ctx=8192` took `53.46s` (warm: `2.89s–5.98s`).
5. **Single Local Model Evaluated So Far:** Only `llama3.2:latest` was installed; multi-model evaluation is scheduled for M7.
6. **Chrome Remote Debugging Not Enabled on Host:** `browser` subagent could not attach to `DevToolsActivePort` on host Chrome.

## 3. Repository & Configuration Observations

- **Unstaged Deletion (`notes.txt`):** 0-byte file from initial commit `bd994c5064563d25b1cdce854d391241edb2b759` deleted in working tree; intentionally preserved untouched.
- **Docker Compose Runtime Note:** `docker-compose.yml` requires `POSTGRES_PASSWORD` and `JWT_SECRET_KEY` to be set in `.env` or shell environment.
