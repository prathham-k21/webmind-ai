# WebMind AI 2.0 — Transactional Outbox & Reconciliation Pattern

## 1. Why an Outbox Is Required

PostgreSQL and Qdrant are separate data stores and do not share a distributed two-phase commit. Executing direct Qdrant deletes/upserts outside a transactional outbox risks orphaned vectors or lost indexing during Qdrant downtime.

## 2. Outbox Lifecycle ([outbox_service.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/services/outbox_service.py))

1. **Atomic Enqueue:** Every `DocumentVersion` upsert, superseded-version cleanup, or `Workspace`/`Project`/`DataSource` deletion writes a `VectorCleanupOutbox` row (`status="pending"`) inside the **same PostgreSQL transaction** as the domain mutation.
2. **Processing:** Workers call `process_outbox_event()`, transitioning `pending -> processing -> completed` after executing deterministic Qdrant `upsert_chunks` (with batch Sentence Transformers embeddings) or `delete_by_filter` (scoped by `workspace_id`).
3. **Bounded Exponential Backoff & Reconciliation:** Transient Qdrant failures increment `attempts`, record `last_error`, and compute `next_retry_at = now + min(300, 2^attempts * 5)`s until `max_attempts`, after which status becomes `failed`. Authorized workspace admins can inspect `/api/v1/system/outbox` and trigger `/api/v1/system/outbox/reconcile` (with optional `include_failed=true`).
