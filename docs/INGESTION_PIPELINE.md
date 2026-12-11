# WebMind AI 2.0 — Asynchronous Ingestion Pipeline

## 1. End-to-End Architecture

```
POST /api/v1/sources/{id}/crawl (or /api/v1/crawl-jobs)
  -> Validate workspace write permission + SSRF URL safety + no active job lock
  -> Persist CrawlJob (status="queued") in PostgreSQL
  -> Enqueue Celery task (webmind.crawl.run_job) via Redis
  -> Return 202 Accepted with job_id

Celery Worker (backend/app/workers/crawl_tasks.py)
  -> Independent SQLAlchemy session_scope() + worker_process_init engine disposal
  -> Re-validate workspace/project/source ownership & SSRF safety
  -> WebsiteCrawler: StaticPageFetcher (requests+BS4) -> PlaywrightBrowserFetcher fallback for SPAs
  -> StructureAwareChunker: heading/paragraph/sentence-preserving chunks
  -> S3ObjectStorage (MinIO): store raw HTML/text snapshot
  -> PostgreSQL transaction: Document + DocumentVersion + DocumentChunk + VectorCleanupOutbox
  -> Outbox processor: SentenceTransformersEmbeddingProvider -> QdrantStore (workspace-isolated)
```

## 2. Operational Endpoints

- `POST /api/v1/crawl-jobs`, `GET /api/v1/crawl-jobs`, `GET /api/v1/crawl-jobs/{job_id}`, `POST /api/v1/crawl-jobs/{job_id}/cancel`
- `POST /api/v1/sources/{source_id}/crawl`
- `GET /api/v1/documents/{document_id}/versions`, `GET /api/v1/documents/{document_id}/chunks`
- `GET /api/v1/system/redis-health`, `GET /api/v1/system/worker-health`, `GET /api/v1/system/storage-health`, `GET /api/v1/system/ingestion-health`, `GET /api/v1/system/outbox`, `POST /api/v1/system/outbox/reconcile`
