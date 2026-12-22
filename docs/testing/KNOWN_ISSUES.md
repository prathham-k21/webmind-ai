# WebMind AI 2.0 — Known Issues & Technical Limitations

**Last Updated:** 2026-12-22

## 1. Security Audit Findings & Residual Limitations

1. **Celery & Backend Running as Container `root` (`uid=0`):**
   - Verified `id` -> `uid=0(root) gid=0(root)` in `webmind-worker` (and `webmind-backend`), emitting Celery's root-user security warning. Both `/app/.cache/huggingface` and `/root/.cache/ms-playwright` are owned by `root:root`.
   - **Security Implication:** Because `webmind-worker` parses untrusted external HTML/JS in headless Chromium (`playwright`) and loads HuggingFace artifacts, an RCE or sandbox escape inside the worker would possess container root privileges and access to runtime secrets (`DATABASE_URL`, `S3_SECRET_KEY`, `JWT_SECRET_KEY`).
   - **Mitigation Path (M8 Hardening):** Run `backend` and `worker` as a non-root UID (`USER appuser`, shared `/opt/pw-browsers` via `PLAYWRIGHT_BROWSERS_PATH`, `chown` on `hf_cache`, and `--uid`).
2. **SSRF / DNS Rebinding TOCTOU Window:** `validate_safe_url()` validates scheme, credentials, blocked extensions, hostnames, IPv4/IPv6/mapped-IPv4 ranges, DNS resolution, manual redirect hops, and Playwright subrequest routes, **but DNS is not socket-pinned inside `urllib3` or Chromium**. Short-TTL DNS rebinding between DNS validation and socket connect, Chromium DNS prefetch/WebRTC side-channels, and post-render byte caps (`page.content()`) remain residual risks requiring an egress HTTP proxy/network firewall in M8/production.
3. **Stale Outbox & Job Reclamation Scheduling:** Lease recovery (`OUTBOX_PROCESSING_TIMEOUT_SECONDS=300` and `reconcile_stuck_indexing_jobs()`) is verified via `POST /api/v1/system/outbox/reconcile` and Celery `reconcile_outbox_task`, but Celery Beat periodic triggers are intentionally deferred unless required in later milestones.

## 2. Environment & Dependency Observations

1. **Host vs Container Tooling:** On Windows host, `boto3` timed out downloading from PyPI (lazy-imported so host tests pass; installed inside Docker images), `npm.cmd`/`npx.cmd` are required under PowerShell execution policy, and existing M1/M2 `.env` / `postgres_data` password alignment (`ALTER USER`) is required if credentials rotate against an initialized volume.
2. **Qdrant Client vs Server Minor Version Warning:** `qdrant-client 1.21.0` emits a compatibility warning against `qdrant/qdrant:v1.13.4` (`all operations passed cleanly`).
3. **Pytest Warnings (25 in Docker / 23 on host):** `HTTP_422_UNPROCESSABLE_ENTITY` deprecation warning in Starlette (`>=1.0`) and `SentenceTransformer.get_sentence_embedding_dimension()` `FutureWarning`.
4. **CPU Mode in Container:** Docker Desktop VM without GPU passthrough selects `device="cpu"` (`all-MiniLM-L6-v2` verified at `57ms`/`38ms` per 32-chunk batch).

## 3. Existing WebMind AI v1 Limitations (Preserved Untouched)

- Ephemeral in-memory Qdrant (`src/vector_db.py`), static-only `requests` scraping (`src/scraper.py`), dense-only retrieval, and `GEMINI_API_KEY` coupling (`src/engine.py`).
