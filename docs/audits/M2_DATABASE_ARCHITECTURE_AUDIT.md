# WebMind AI 2.0 — M2 Database Architecture Audit

**Audit Date:** 2026-12-11  
**Target Scope:** PostgreSQL, SQLAlchemy, Alembic, Qdrant (`backend/`), and M3 Readiness  
**Repository:** `prathham-k21/webmind-ai` (`main` @ `f23d48b`)  
**Overall M3 Readiness Assessment:** **READY WITH CONDITIONS**

---

## 1. Executive Summary

The M2 relational and vector persistence foundation is cleanly structured around SQLAlchemy 2.0 declarative mappings, native UUID primary keys, linear Alembic migrations (`0001` -> `0002`), workspace-scoped RBAC authorization, and a dedicated `QdrantStore` enforcing mandatory `workspace_id` filters and embedding dimension checks.

**Key Audit Outcomes:**
- **Strengths Verified in Code:** SQLAlchemy 2.0 `Mapped`/`mapped_column` + `select()` patterns, per-request `get_db()` session lifecycle, parameterized queries, Argon2id + JWT auth isolation, and deterministic UUIDv5 Qdrant point IDs.
- **Corrective Fixes Applied Safely During Audit:**
  1. Enabled SQLite `PRAGMA foreign_keys=ON` in `build_engine()` ([session.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/db/session.py)) so local SQLite test runs enforce foreign-key constraints consistently with PostgreSQL.
  2. Added mandatory `embedding_model` filtering to `QdrantStore.search()`, added `document_id` filtering and mandatory `workspace_id` validation to `QdrantStore.delete_by_filter()` ([qdrant_store.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/vector_store/qdrant_store.py)).
  3. Added focused audit tests in [test_db_audit.py](file:///e:/Generative%20AI/WebMind-AI/backend/tests/test_db_audit.py) and [test_qdrant_store.py](file:///e:/Generative%20AI/WebMind-AI/backend/tests/test_qdrant_store.py) covering session rollback/close, FK `RESTRICT`/`CASCADE`, unique constraints, incremental `0001 -> 0002` migration preservation, duplicate vector upserts, model isolation, and Qdrant-outage deletion resilience.
- **Execution Caveat in This Session:** Docker Desktop daemon was not running on the host (`open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified`), and `psycopg` is not installed in the host Python environment. Therefore, **this session verified 34/34 unit/SQLite/in-memory-Qdrant tests and offline Alembic history**, while live PostgreSQL + live Qdrant execution of the expanded 35-test suite remains **REQUIRED BEFORE M3** (the prior 31-test M2 suite passed against live PostgreSQL + Qdrant on 2026-12-09 at commit `f23d48b`).

---

## 2. SQLAlchemy Implementation Findings

- **Observed Versions:** Host Python: `SQLAlchemy 2.0.49`, `Alembic 1.18.4`, `qdrant-client 1.17.1`. Docker `backend/requirements.txt` pins `sqlalchemy>=2.0.36,<3.0.0`, `alembic>=1.14.0,<2.0.0`, `psycopg[binary]>=3.2.0,<4.0.0`, `qdrant-client>=1.12.0,<2.0.0`.
- **Declarative & Query Style (`VERIFIED`):**
  - `Base(DeclarativeBase)` in [base.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/db/base.py); all 7 ORM models use SQLAlchemy 2.0 `Mapped[...]` and `mapped_column(...)`.
  - All production endpoints and [deps.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/api/deps.py) use 2.x `select()`, `db.scalar()`, `db.scalars()`, and `db.execute()`. (Minor test-only exception: `db.query(User)` in [test_workspaces_projects_sources.py](file:///e:/Generative%20AI/WebMind-AI/backend/tests/test_workspaces_projects_sources.py#L176).)
- **Session Lifecycle & Pooling ([session.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/db/session.py)) (`VERIFIED` for API / `GAP` for Celery):**
  - `get_engine()` and `get_session_factory()` use `@lru_cache` with `pool_pre_ping=True`, `autoflush=False`, `autocommit=False`, `expire_on_commit=False`.
  - `get_db()` opens one `Session` per FastAPI request and reliably closes it in `finally: db.close()` (rolling back uncommitted state). Sessions are never shared across requests.
  - **M3 Gap:** No `contextmanager` session helper exists for Celery tasks, and `build_engine()` does not expose `pool_size`/`max_overflow`/`pool_recycle` or `engine.dispose()` on Celery `worker_process_init` forks.
- **Transactions & Rollbacks:** `register_user` and `create_source` handle `IntegrityError` with `db.rollback()`. Single-resource authorization chains in `deps.py` (`get_source_with_member`, `get_document_with_member`) perform 3–5 sequential round-trip `SELECT`s per request (constant O(1), not unbounded O(N), though joinable into 1 query). List endpoints (`list_workspaces`, `list_projects`, `list_sources`, `list_documents`) use single joined queries without N+1 loops, though none implement pagination yet.

---

## 3. PostgreSQL Schema Findings

Inspected [user.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/models/user.py), [workspace.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/models/workspace.py), [project.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/models/project.py), [knowledge.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/models/knowledge.py), [mixins.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/models/mixins.py), and [0002_m2_workspace_domain.py](file:///e:/Generative%20AI/WebMind-AI/backend/alembic/versions/0002_m2_workspace_domain.py):

- **Primary Keys & Types:** All M2 tables use native UUID PKs (`sa.Uuid()`), timezone-aware `DateTime(timezone=True)` timestamps, and strict `nullable=False` defaults on core identifiers.
- **Referential Integrity:**
  - `workspaces.owner_id -> users.id (ondelete="RESTRICT")` protects workspace owners from accidental deletion.
  - `workspace_members`, `projects`, `data_sources`, and `documents` enforce `ondelete="CASCADE"` at the PostgreSQL DDL level.
  - **Loading/Cascade Risk:** ORM relationships define `cascade="all, delete-orphan"` without `passive_deletes=True`, causing SQLAlchemy to `SELECT` and row-delete children in Python memory before DB cascade fires.
- **Indexes & Constraints Risk:**
  - `uq_workspace_members_workspace_user` and `uq_data_sources_project_canonical_url` are properly defined.
  - **PostgreSQL B-tree Index Size Risk:** `data_sources.canonical_url` and `documents.canonical_url` are `String(2048)` with direct B-tree indexes (`ix_data_sources_canonical_url`, `ix_documents_canonical_url`, plus `uq_data_sources_project_canonical_url`). In PostgreSQL, B-tree index rows are capped at ~2704 bytes; multi-byte UTF-8 URLs approaching 1000+ characters will raise `ProgramLimitError` unless indexed via a SHA-256 `url_hash` column.
  - **Missing `documents` Uniqueness for Multi-Page Crawls:** `documents` has no unique constraint on `(data_source_id, canonical_url)` or `(project_id, canonical_url)`. Safe in M2 (1 `Document` per `DataSource`), but unsafe under concurrent M3 domain crawls.
  - **ORM-Only `onupdate`:** `TimestampMixin.updated_at` relies on SQLAlchemy `onupdate=func.now()` rather than a PostgreSQL `BEFORE UPDATE` trigger.

---

## 4. Alembic Migration Findings

- **History Inspection (`alembic history --verbose`, `alembic heads`):** Linear history `<base> -> 0001_initial_system_probes -> 0002_m2_workspace_domain (head)` with no branches or conflicts.
- **Model/Migration Alignment:** All 7 models in `app.models.__init__` match `0001` and `0002` DDL (tables, columns, FKs, unique constraints, and indexes).
- **Empty & Incremental Upgrade Verification:**
  - Verified `base -> head` and `base -> 0001 -> (insert row) -> 0002` on SQLite in this session (`PASSED`).
  - Live PostgreSQL `alembic current` (`0002_m2_workspace_domain (head)`) and `base -> head -> base` passed on 2026-12-09 at `f23d48b`; **not re-run in this session** due to Docker Desktop being stopped.

---

## 5. Qdrant Integration & Cross-Store Consistency Findings

Inspected [qdrant_store.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/vector_store/qdrant_store.py) and deletion hooks in `workspaces.py`, `projects.py`, `sources.py`:

| Design Property | M2 Status | Assessment & Gaps |
|---|---|---|
| 1. Stable vector point IDs | `IMPLEMENTED` | Deterministic `uuid5(ns, f"{document_id}:{chunk_index}:{embedding_model}")` prevents duplicate points on identical re-upserts. |
| 2. PostgreSQL chunk backing (`M3`) | `PLANNED` | `document_versions` and `document_chunks` do not exist yet (expected for M2); payload currently lacks `document_version_id` and `chunk_id`. |
| 3. Payload resolves PostgreSQL records | `IMPLEMENTED` | Stores `workspace_id`, `project_id`, `source_id`, `document_id`, `canonical_url`, `chunk_index`, `embedding_model`, `embedding_dimension`, `text_preview`. |
| 4. Mandatory workspace filter | `VERIFIED` | `search()` and (after audit fix) `delete_by_filter()` reject missing `workspace_id` and attach `FieldCondition(key="workspace_id")`. |
| 5. No uncontrolled orphaned vectors | `PARTIAL / RISK` | `delete_workspace`/`delete_project`/`delete_source` commit PostgreSQL first and best-effort call `qdrant.delete_by_filter(...)`; Qdrant downtime leaves orphans without a retry/outbox table. |
| 6. Re-indexing without duplicates | `PARTIAL / RISK` | Same-count re-upserts overwrite via UUIDv5, **but** shrinking a document from $N$ to $M < N$ chunks leaves chunks $M..N-1$ orphaned unless `delete_by_filter(document_id=...)` (or `document_version_id` filtering) is run. |
| 7. Embedding model & dimension safety | `VERIFIED` | `ensure_collection()` rejects dimension mismatches; audit fix added `embedding_model` filter to `search()` so same-dimension models never collide. |
| 8. Documented consistency strategy | `GAP -> ADDRESSED` | PostgreSQL and Qdrant are **not** transactionally atomic; reconciliation strategy documented below. |

### Recommended PostgreSQL <-> Qdrant Consistency Strategy (For M3)

1. **Versioned Document Indexing (Zero Stale-Chunk Window):** Create a new `document_versions` row (`status="indexing"`) and `document_chunks` rows in PostgreSQL -> upsert vectors with `document_version_id` + `chunk_id` in payload (using `uuid5(ns, f"{chunk_id}:{embedding_model}")`) -> atomically flip `documents.active_version_id` & `status="indexed"` in PostgreSQL -> delete superseded `document_version_id` vectors from Qdrant.
2. **Idempotent Upserts & Retries:** Celery tasks retry transient Qdrant errors with exponential backoff; deterministic `uuid5` point IDs make retries safe.
3. **Outbox / Reconciliation Cleanup:** Record pending vector deletions in a PostgreSQL `vector_cleanup_jobs` (outbox) table inside the same DB transaction as `DELETE` or version supersession, processed asynchronously by Celery with periodic reconciliation scanning for orphaned Qdrant `document_id`/`workspace_id` entries.

---

## 6. Tenant Isolation Findings

- **API & DB Paths (`VERIFIED`):** All workspace, project, source, and document endpoints resolve ownership up to `workspace_members` and enforce `WRITE_ROLES` (`owner`/`admin`/`editor`) and `ADMIN_ROLES` (`owner`/`admin`). Cross-workspace `project_id`, `source_id`, or `document_id` access returns `403 Forbidden`.
- **Qdrant Isolation (`VERIFIED`):** `search()` and `delete_by_filter()` require `workspace_id` and filter by `embedding_model`.
- **M3 Worker Boundary (`PLANNED`):** Celery tasks must accept `(workspace_id, project_id, source_id)` and re-validate the PostgreSQL ownership chain before crawling or indexing.
- **Credentials & SQL Safety (`VERIFIED`):** All DB/JWT credentials load from env; all queries use SQLAlchemy parameterization; no passwords/tokens are logged.

---

## 7. Transaction & Consistency Risks Summary

1. PostgreSQL + Qdrant dual-write lack of outbox/reconciliation on `DELETE` failures.
2. Re-indexing a modified document without `document_version_id` or pre-deletion leaves tail-chunk orphans.
3. Single-resource auth dependencies (`deps.py`) execute 3–5 sequential DB round-trips per call.
4. `get_qdrant_store()` instantiates a fresh `QdrantClient` per request instead of sharing a cached client.

---

## 8. M3 Readiness Assessment

**Verdict: `READY WITH CONDITIONS`**

The M2 core schema, auth boundaries, migrations, and `QdrantStore` foundations are sound, **provided the following conditions are satisfied prior to / at the start of M3:**
1. Re-run the expanded 35-test `pytest` suite against live Docker PostgreSQL + live Qdrant once Docker Desktop is running.
2. Add M3 schema tables (`crawl_jobs`, `document_versions`, `document_chunks`, `vector_cleanup_outbox`) with `url_hash` (`CHAR(64)`) unique constraints instead of raw `VARCHAR(2048)` B-tree indexes.
3. Add a Celery `session_scope()` context manager with `worker_process_init` `engine.dispose()`, `passive_deletes=True` on large cascade relations, and list-endpoint pagination.

---

## 9. Identified Defects (Classified)

| ID | Severity | Area | Finding | Status |
|---|---|---|---|---|
| AUD-01 | **High** | Consistency | PostgreSQL `DELETE` commits before Qdrant `delete_by_filter`; Qdrant outage leaves permanent orphaned vectors without retry/outbox | Open (M3 condition) |
| AUD-02 | **High** | PostgreSQL | B-tree indexes & unique constraint on `String(2048)` `canonical_url` can exceed PostgreSQL's 2704-byte B-tree page limit on long UTF-8 URLs | Open (M3 condition) |
| AUD-03 | **Medium** | Qdrant | `QdrantStore.search()` did not filter by `embedding_model` (risking cross-model collision for equal-dimension models) and `delete_by_filter()` lacked `document_id` & `workspace_id` guard | **Fixed in audit** ([qdrant_store.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/vector_store/qdrant_store.py)) |
| AUD-04 | **Medium** | M3 Schema | `documents` lacks `(data_source_id, canonical_url)` uniqueness & `document_versions`/`document_chunks` tables needed for multi-page idempotent crawls and stale-chunk cleanup | Open (M3 prerequisite) |
| AUD-05 | **Medium** | ORM / Scaling | Parent deletes (`Workspace`/`Project`/`DataSource`) lack `passive_deletes=True`, loading descendants into Python memory; list endpoints lack pagination | Open (M3 condition) |
| AUD-06 | **Medium** | Sessions | No Celery context-managed session helper or `worker_process_init` engine disposal for preforked workers | Open (M3 prerequisite) |
| AUD-07 | **Low** | Tests / SQLite | Host SQLite engine did not enable `PRAGMA foreign_keys=ON`, masking FK violations in unit tests | **Fixed in audit** ([session.py](file:///e:/Generative%20AI/WebMind-AI/backend/app/db/session.py)) |
| AUD-08 | **Low** | Performance | `get_source_with_member` / `get_document_with_member` make 4–5 sequential queries; `get_qdrant_store()` creates a new client per request | Open (Recommended optimization) |
| AUD-09 | **Low** | Schema | `TimestampMixin.updated_at` uses ORM `onupdate` rather than DB trigger; `users.email` case-insensitivity enforced in Pydantic only | Open (Acceptable) |

---

## 10. Recommended Corrective Actions

1. **Immediate (Before Starting M3 Code):** Start Docker Desktop and execute `docker compose up -d` followed by `pytest` against live PostgreSQL + Qdrant (`TEST_DATABASE_URL`, `TEST_QDRANT_URL`) to verify all 35 tests pass in the real services.
2. **Start of M3 (`0003_m3_ingestion_pipeline` migration):**
   - Introduce `url_hash` (`String(64)`) indexed/unique columns for long URLs, `crawl_jobs`, `document_versions`, `document_chunks`, and `vector_cleanup_outbox`.
   - Implement `session_scope()`, configurable pool sizes, `worker_process_init` `engine.dispose()`, `passive_deletes=True`, and pagination (`limit`/`offset`).
   - Implement versioned `QdrantStore` indexing (`document_version_id`, `chunk_id`) + outbox deletion cleanup.
