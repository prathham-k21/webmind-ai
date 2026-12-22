"""Add M4 hybrid retrieval indexes and PostgreSQL search_vector column.

Revision ID: 0004_m4_hybrid_retrieval
Revises: 0003_m3_ingestion_pipeline
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_m4_hybrid_retrieval"
down_revision: str | Sequence[str] | None = "0003_m3_ingestion_pipeline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add active-version lookup index and PostgreSQL full-text search_vector."""
    bind = op.get_bind()

    op.create_index(
        "ix_documents_ws_active_version",
        "documents",
        ["workspace_id", "active_version_id"],
        unique=False,
    )

    if bind.dialect.name == "postgresql":
        # Two-argument to_tsvector('simple', ...) + regexp_replace(..., 'g') + lower()
        # are all IMMUTABLE in PostgreSQL. Truncating tokens >256 chars via two {128}
        # blocks (within Postgres POSIX {0,255} DUPMAX limit) preserves exact 1:1 parity
        # with Python tokenize_for_bm25() and prevents >2046-byte tsvector warnings.
        op.execute(
            "ALTER TABLE document_chunks "
            "ADD COLUMN search_vector tsvector "
            "GENERATED ALWAYS AS ("
            "to_tsvector('simple', regexp_replace("
            "regexp_replace(lower(text), '[^a-z0-9]+', ' ', 'g'), "
            "'([a-z0-9]{128}[a-z0-9]{128})[a-z0-9]+', '\\1', 'g'"
            "))"
            ") STORED"
        )
        op.execute(
            "CREATE INDEX ix_document_chunks_search_vector "
            "ON document_chunks USING GIN (search_vector)"
        )


def downgrade() -> None:
    """Remove M4 retrieval indexes and PostgreSQL search_vector column."""
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_document_chunks_search_vector")
        op.execute("ALTER TABLE document_chunks DROP COLUMN IF EXISTS search_vector")

    op.drop_index("ix_documents_ws_active_version", table_name="documents")
