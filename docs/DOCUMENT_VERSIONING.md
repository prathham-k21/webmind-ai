# WebMind AI 2.0 — Document Versioning & Deduplication

## 1. Hashing & Uniqueness Strategy

- **URL Deduplication:** Canonicalized URLs are hashed via SHA-256 (`url_hash: String(64)`), avoiding PostgreSQL's 2704-byte B-tree index limit on long UTF-8 URLs. Both `data_sources` and `documents` enforce `(project_id, url_hash)` uniqueness.
- **Content-Hash Versioning ([ingestion_service.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/services/ingestion_service.py)):**
  1. Compute `content_hash = sha256(extracted_text)`.
  2. Look up `Document` by `(project_id, url_hash)`.
  3. Compare `content_hash` against the latest `DocumentVersion.content_hash`.
  4. **Unchanged content:** Update `last_crawled_at` without creating a duplicate `DocumentVersion`.
  5. **Changed content:** Upload snapshot to `ObjectStorage`, create `DocumentVersion` with `version_number = max + 1`, generate `DocumentChunk` rows, update `Document.active_version_id`, and emit outbox events to index the new version and delete vectors belonging to the superseded version.
- **Immutability:** Historical `DocumentVersion` and `DocumentChunk` rows are preserved in PostgreSQL.
