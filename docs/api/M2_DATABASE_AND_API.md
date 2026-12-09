# WebMind AI 2.0 — Database Schema & M2 API Reference

**Milestone:** M2 — Workspace Domain Model & Knowledge Base CRUD  
**Alembic Head:** `0002_m2_workspace_domain`

## 1. PostgreSQL Schema (`0001` + `0002`)

| Table | Purpose | Key Constraints & Indexes |
|---|---|---|
| `system_probes` | M1 persistence smoke checks | PK `id` (integer) |
| `users` | Registered platform accounts | PK `id` (UUID), unique indexed `email`, `password_hash` (Argon2id), `is_active`, timestamps |
| `workspaces` | Isolated knowledge workspaces | PK `id` (UUID), FK `owner_id -> users.id` (`RESTRICT`, indexed), `name`, timestamps |
| `workspace_members` | Role-based workspace membership | PK `id` (UUID), FK `workspace_id` (`CASCADE`), FK `user_id` (`CASCADE`), `role` (`owner`/`admin`/`editor`/`viewer`), unique `(workspace_id, user_id)` |
| `projects` | Workspace-scoped research projects | PK `id` (UUID), FK `workspace_id` (`CASCADE`, indexed), `name`, `description`, timestamps |
| `data_sources` | Registered web URLs per project | PK `id` (UUID), FK `project_id` (`CASCADE`, indexed), `url`, indexed `canonical_url`, indexed `domain`, `status`, unique `(project_id, canonical_url)` |
| `documents` | Persistent document metadata per source | PK `id` (UUID), FK `data_source_id` (`CASCADE`, indexed), indexed `canonical_url`, `title`, indexed `content_hash`, `status`, timestamps |

## 2. Qdrant Collection Strategy (`QdrantStore`)

- **Collection:** `QDRANT_COLLECTION_NAME` (default `webmind_chunks`), Cosine distance, vector dimension validated against `EMBEDDING_DIMENSION` (`384`).
- **Payload Indexes:** `workspace_id`, `project_id`, `source_id`, `document_id`, `embedding_model`, `embedding_dimension`.
- **Deterministic Point IDs:** `uuid5(namespace, f"{document_id}:{chunk_index}:{embedding_model}")`.
- **Tenant Isolation:** Every `search()` and `delete_by_filter()` call requires `workspace_id`.

## 3. M2 API Endpoints (`/api/v1`)

- **Auth:**
  - `POST /api/v1/auth/register` — Register user (`201`, rate-limited)
  - `POST /api/v1/auth/login` — Authenticate and issue Bearer JWT (`200`, rate-limited)
  - `GET /api/v1/auth/me` — Current user profile (`200`)
- **Workspaces (Bearer JWT required):**
  - `POST /api/v1/workspaces` — Create workspace and owner membership (`201`)
  - `GET /api/v1/workspaces` — List user's workspaces (`200`)
  - `GET /api/v1/workspaces/{workspace_id}` — Get workspace (`200` member, `403` non-member, `404` missing)
  - `PATCH /api/v1/workspaces/{workspace_id}` — Rename workspace (`owner`/`admin`)
  - `DELETE /api/v1/workspaces/{workspace_id}` — Delete workspace (`owner`, cascades DB + Qdrant cleanup)
- **Projects (Bearer JWT required):**
  - `POST /api/v1/projects` (`owner`/`admin`/`editor`), `GET /api/v1/projects` (`?workspace_id=`), `GET /api/v1/projects/{project_id}`, `PATCH /api/v1/projects/{project_id}`, `DELETE /api/v1/projects/{project_id}` (`owner`/`admin`)
- **Knowledge Base Metadata (Bearer JWT required):**
  - `POST /api/v1/sources` (`owner`/`admin`/`editor`; canonicalizes URL, creates `DataSource` + initial `Document`)
  - `GET /api/v1/sources` (`?project_id=` or `?workspace_id=`), `GET /api/v1/sources/{source_id}`, `DELETE /api/v1/sources/{source_id}`
  - `GET /api/v1/documents` (`?source_id=` / `?project_id=` / `?workspace_id=`), `GET /api/v1/documents/{document_id}`
- **System Diagnostics:**
  - `GET /health`, `GET /api/v1/health`, `GET /api/v1/system/llm-health`, `GET /api/v1/system/hardware`, `GET /api/v1/system/qdrant-health`, `POST`/`GET /api/v1/system/probes`
