# WebMind AI 2.0 — Raw Snapshot Object Storage

## 1. Abstraction & MinIO Integration

- **Interface ([base.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/storage/base.py)):** `ObjectStorage` defines `put_object()`, `get_object()`, `exists()`, `delete_object()`, and `health_check()`.
- **S3 Adapter ([s3.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/storage/s3.py)):** `S3ObjectStorage` uses `boto3` configured via `S3_ENDPOINT_URL`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET_NAME`, and `S3_REGION`. Locally in Docker Compose, `minio` + `minio-init` provide S3-compatible storage on port `9000` (console `9001`).
- **Content-Addressed Keys:** Raw HTML/text snapshots are stored at `workspaces/{workspace_id}/documents/{document_id}/{content_hash}.{ext}`. PostgreSQL stores only the `storage_key` reference and extracted text, keeping large raw HTML payloads out of relational tables.
