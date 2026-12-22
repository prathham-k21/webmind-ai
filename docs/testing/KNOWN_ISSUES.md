# WebMind AI 2.0 — Known Issues & Technical Limitations

**Last Updated:** 2026-12-23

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
3. **Pytest Warnings (38 in Docker / 28 on host):** `HTTP_422_UNPROCESSABLE_ENTITY` deprecation warning in Starlette (`>=1.0`), `qdrant-client` vs server version warning, and `SentenceTransformer.get_sentence_embedding_dimension()` `FutureWarning`.
4. **CPU Mode in Container:** Docker Desktop VM without GPU passthrough selects `device="cpu"` (`all-MiniLM-L6-v2` verified at `57ms`/`38ms` per 32-chunk batch).
5. **M4.1–M4.6 Scope & Runtime Notes:**
   - The running Docker Compose `backend` and `worker` containers still execute the pre-M4 cached image (`No rebuild` rule during verification); rebuild/restart those containers before running production M4 HTTP/worker paths so `pypdf>=5.0.0,<7.0.0` is installed natively and Alembic applies `0004_m4_hybrid_retrieval` + `0005_m4_conversations` to the `webmind` database (`webmind_test` is already verified against `0005` and live `pypdf`).
   - `SparseBM25Retriever` computes `avgdl` via PostgreSQL regex splitting across active `dc.text` at query time (~47 ms at 1,000 chunks, ~484–505 ms at 10,000 chunks, ~924–927 ms at 20,000 chunks, representing ~92% of rare-term retrieval latency at 10k) and fetches all GIN-matched candidates before Python scoring; consequently `HybridRetriever` inherits this sparse `avgdl` scaling cost on large workspaces until an indexed/stored `bm25_token_count` column is evaluated.
   - **Cross-Encoder Reranker Behavior (`cross-encoder/ms-marco-MiniLM-L-6-v2`):** Cold loading on CPU takes `~7.72s` (~`764 MB` RAM) and scoring 20 candidates adds `~109.7 ms` median (`p95=202.9 ms`), bringing container `VmHWM` to `~1.11 GB` alongside `all-MiniLM-L6-v2`. While effective at suppressing keyword-stuffed non-answer passages, MS-MARCO Cross-Encoder slightly lowered `semantic_paraphrase` `NDCG@10` (`1.0000 -> 0.8602`) on our 20-query domain corpus when exact lexical tokens were absent; `RERANKER_ENABLED=false` by default keeps Hybrid RRF as the default strategy while preserving opt-in `use_reranker`.
   - `HybridRetriever` executes `DenseRetriever` and `SparseBM25Retriever` sequentially on the single request SQLAlchemy `Session` (preventing concurrent session sharing); grounded RAG generation reuses this sequential flow.
   - **M4.4 Citation & Prompt-Injection Scope Limits:**
     - Heuristic sentence splitting (`_split_heuristic_claims`) uses punctuation/newline regex rules and lexical overlap (`_content_tokens`) computes non-stopword token overlap; neither proves semantic entailment nor replaces human verification.
     - Streaming `answer_stream()` emits incremental text deltas with `citations_validated=False` and validates citations only after generation completes (`event_type="final"`, `citations_validated=True`); invalid `[k]` markers are stripped only in the final payload.
     - System instructions and `<evidence>` XML-tag escaping treat retrieved text as untrusted data, which reduces but cannot mathematically eliminate all prompt-injection risks against arbitrary adversarial web text.
   - **M4.5 Ask API & Follow-Up Limitations:**
     - Follow-up retrieval prepends the previous user turn snippet when re-querying `HybridRetriever` rather than calling an extra LLM query-rewriter step; abrupt topic switches within one 4-turn conversation can blend lexical terms until starting a new conversation.
   - **M4.6 PDF Ingestion Limitations:**
     - Scanned/image-only PDFs with zero extractable text raise `pdf_scanned_no_text` cleanly without creating blank chunks; OCR is intentionally excluded under lean product development.
     - Password-protected PDFs (requiring non-empty user passwords) fail cleanly with `pdf_encrypted`; PDFs exceeding `PDF_MAX_PAGES=200` or `PDF_MAX_EXTRACTED_CHARS=2000000` are safely truncated with `truncated_pages` / `truncated_chars` recorded in `DocumentVersion.extraction_metadata`.
     - React Research & Report Export UI (`M5`) remains planned as the next milestone.

## 3. Existing WebMind AI v1 Limitations (Preserved Untouched)

- Ephemeral in-memory Qdrant (`src/vector_db.py`), static-only `requests` scraping (`src/scraper.py`), dense-only retrieval, and `GEMINI_API_KEY` coupling (`src/engine.py`).
