# ADR-002: Database and Storage Strategy

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

WebMind AI v1 stores all chunks in Qdrant `:memory:` and tracks indexed URLs only in Streamlit `st.session_state`. Reloading the app wipes the knowledge base, and there is no relational model for workspaces, crawl jobs, passages, conversations, or reports.

## Decision

Separate persistence responsibilities across four purpose-built stores:
1. **PostgreSQL (via SQLAlchemy + Alembic):** System of record for relational domain state, metadata, job statuses, conversation history, and audit/verification records.
2. **Qdrant (Persistent server/volume):** Vector storage and filtered semantic retrieval with payload references back to PostgreSQL IDs.
3. **Redis:** Celery message broker, task state, and short-lived caching.
4. **S3-Compatible Object Storage (M3+):** Raw scraped HTML snapshots and exported research artifacts.

In M1, only the PostgreSQL connection, SQLAlchemy session lifecycle, Alembic migration framework, and a minimal persistence verification model (`system_probes`) are implemented.

## Rationale

- Relational integrity, transactions, and schema migrations belong in PostgreSQL/Alembic rather than vector payloads.
- Vector similarity search belongs in Qdrant.
- Keeping raw HTML blobs and export files in S3 avoids bloating PostgreSQL rows.

## Consequences

- Services must maintain consistency between PostgreSQL metadata and Qdrant vector points (using PostgreSQL IDs as canonical identifiers).
- All database schema changes must go through versioned Alembic migrations.
