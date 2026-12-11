"""Add M3 ingestion tables, url_hash deduplication, and document versioning.

Revision ID: 0003_m3_ingestion_pipeline
Revises: 0002_m2_workspace_domain
Create Date: 2026-12-11
"""

from collections.abc import Sequence
import hashlib

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_m3_ingestion_pipeline"
down_revision: str | Sequence[str] | None = "0002_m2_workspace_domain"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONVariant = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def _sha256_url(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def upgrade() -> None:
    """Extend data_sources/documents with url_hash and create M3 tables."""
    bind = op.get_bind()

    # 1. data_sources: add url_hash, backfill, replace long canonical_url index/unique constraint
    op.add_column("data_sources", sa.Column("url_hash", sa.String(length=64), nullable=True))
    rows = bind.execute(sa.text("SELECT id, canonical_url FROM data_sources")).fetchall()
    for row in rows:
        bind.execute(
            sa.text("UPDATE data_sources SET url_hash = :url_hash WHERE id = :id"),
            {"url_hash": _sha256_url(row.canonical_url), "id": row.id},
        )

    with op.batch_alter_table("data_sources") as batch_op:
        batch_op.alter_column("url_hash", existing_type=sa.String(length=64), nullable=False)
        batch_op.drop_constraint("uq_data_sources_project_canonical_url", type_="unique")
        batch_op.drop_index("ix_data_sources_canonical_url")
        batch_op.create_index("ix_data_sources_url_hash", ["url_hash"], unique=False)
        batch_op.create_unique_constraint(
            "uq_data_sources_project_url_hash", ["project_id", "url_hash"]
        )

    # 2. documents: add project_id, workspace_id, url_hash, active_version_id, last_crawled_at, error_message
    op.add_column("documents", sa.Column("project_id", sa.Uuid(), nullable=True))
    op.add_column("documents", sa.Column("workspace_id", sa.Uuid(), nullable=True))
    op.add_column("documents", sa.Column("url_hash", sa.String(length=64), nullable=True))
    op.add_column("documents", sa.Column("active_version_id", sa.Uuid(), nullable=True))
    op.add_column(
        "documents", sa.Column("last_crawled_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("documents", sa.Column("error_message", sa.Text(), nullable=True))

    doc_rows = bind.execute(
        sa.text(
            "SELECT d.id, d.canonical_url, ds.project_id, p.workspace_id "
            "FROM documents d "
            "JOIN data_sources ds ON ds.id = d.data_source_id "
            "JOIN projects p ON p.id = ds.project_id"
        )
    ).fetchall()
    for row in doc_rows:
        bind.execute(
            sa.text(
                "UPDATE documents SET project_id = :project_id, workspace_id = :workspace_id, "
                "url_hash = :url_hash WHERE id = :id"
            ),
            {
                "project_id": row.project_id,
                "workspace_id": row.workspace_id,
                "url_hash": _sha256_url(row.canonical_url),
                "id": row.id,
            },
        )

    with op.batch_alter_table("documents") as batch_op:
        batch_op.alter_column("project_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.alter_column("workspace_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.alter_column("url_hash", existing_type=sa.String(length=64), nullable=False)
        batch_op.drop_index("ix_documents_canonical_url")
        batch_op.create_foreign_key(
            "fk_documents_project_id_projects",
            "projects",
            ["project_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_foreign_key(
            "fk_documents_workspace_id_workspaces",
            "workspaces",
            ["workspace_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_index("ix_documents_project_id", ["project_id"], unique=False)
        batch_op.create_index("ix_documents_workspace_id", ["workspace_id"], unique=False)
        batch_op.create_index("ix_documents_url_hash", ["url_hash"], unique=False)
        batch_op.create_index("ix_documents_active_version_id", ["active_version_id"], unique=False)
        batch_op.create_unique_constraint(
            "uq_documents_project_url_hash", ["project_id", "url_hash"]
        )

    # 3. crawl_jobs
    op.create_table(
        "crawl_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("celery_task_id", sa.String(length=255), nullable=True),
        sa.Column("crawl_mode", sa.String(length=32), nullable=False),
        sa.Column("max_depth", sa.Integer(), nullable=False),
        sa.Column("max_pages", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("total_pages", sa.Integer(), nullable=False),
        sa.Column("processed_pages", sa.Integer(), nullable=False),
        sa.Column("failed_pages", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_id"], ["data_sources.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_crawl_jobs_celery_task_id", "crawl_jobs", ["celery_task_id"], unique=False)
    op.create_index("ix_crawl_jobs_project_id", "crawl_jobs", ["project_id"], unique=False)
    op.create_index("ix_crawl_jobs_requested_by", "crawl_jobs", ["requested_by"], unique=False)
    op.create_index("ix_crawl_jobs_source_id", "crawl_jobs", ["source_id"], unique=False)
    op.create_index("ix_crawl_jobs_source_status", "crawl_jobs", ["source_id", "status"], unique=False)
    op.create_index("ix_crawl_jobs_status", "crawl_jobs", ["status"], unique=False)
    op.create_index("ix_crawl_jobs_workspace_id", "crawl_jobs", ["workspace_id"], unique=False)
    op.create_index(
        "ix_crawl_jobs_workspace_status", "crawl_jobs", ["workspace_id", "status"], unique=False
    )

    # 4. document_versions
    op.create_table(
        "document_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=True),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=True),
        sa.Column("extracted_text", sa.Text(), nullable=True),
        sa.Column("extraction_metadata", JSONVariant, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "version_number", name="uq_document_versions_doc_version"),
        sa.UniqueConstraint("id", "document_id", name="uq_document_versions_id_document_id"),
    )
    op.create_index(
        "ix_document_versions_content_hash", "document_versions", ["content_hash"], unique=False
    )
    op.create_index(
        "ix_document_versions_document_id", "document_versions", ["document_id"], unique=False
    )

    with op.batch_alter_table("documents") as batch_op:
        batch_op.create_foreign_key(
            "fk_documents_active_version_same_doc",
            "document_versions",
            ["active_version_id", "id"],
            ["id", "document_id"],
            deferrable=True,
            initially="DEFERRED",
        )

    # 5. document_chunks
    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_version_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("metadata", JSONVariant, nullable=False),
        sa.Column("vector_point_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_version_id"], ["document_versions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_version_id", "chunk_index", name="uq_document_chunks_version_index"
        ),
    )
    op.create_index(
        "ix_document_chunks_content_hash", "document_chunks", ["content_hash"], unique=False
    )
    op.create_index(
        "ix_document_chunks_document_version_id",
        "document_chunks",
        ["document_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_document_chunks_vector_point_id", "document_chunks", ["vector_point_id"], unique=False
    )

    # 6. vector_cleanup_outbox
    op.create_table(
        "vector_cleanup_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operation_type", sa.String(length=32), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("document_version_id", sa.Uuid(), nullable=True),
        sa.Column("payload", JSONVariant, nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_vector_cleanup_outbox_document_id",
        "vector_cleanup_outbox",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        "ix_vector_cleanup_outbox_document_version_id",
        "vector_cleanup_outbox",
        ["document_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_vector_cleanup_outbox_status", "vector_cleanup_outbox", ["status"], unique=False
    )
    op.create_index(
        "ix_vector_cleanup_outbox_workspace_id",
        "vector_cleanup_outbox",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        "ix_vector_outbox_status_next_retry",
        "vector_cleanup_outbox",
        ["status", "next_retry_at"],
        unique=False,
    )


def downgrade() -> None:
    """Revert M3 tables and restore M2 data_sources/documents schema."""
    op.drop_index("ix_vector_outbox_status_next_retry", table_name="vector_cleanup_outbox")
    op.drop_index("ix_vector_cleanup_outbox_workspace_id", table_name="vector_cleanup_outbox")
    op.drop_index("ix_vector_cleanup_outbox_status", table_name="vector_cleanup_outbox")
    op.drop_index("ix_vector_cleanup_outbox_document_version_id", table_name="vector_cleanup_outbox")
    op.drop_index("ix_vector_cleanup_outbox_document_id", table_name="vector_cleanup_outbox")
    op.drop_table("vector_cleanup_outbox")

    op.drop_index("ix_document_chunks_vector_point_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_document_version_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_content_hash", table_name="document_chunks")
    op.drop_table("document_chunks")

    op.drop_index("ix_document_versions_document_id", table_name="document_versions")
    op.drop_index("ix_document_versions_content_hash", table_name="document_versions")
    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_constraint("fk_documents_active_version_same_doc", type_="foreignkey")
    op.drop_table("document_versions")

    op.drop_index("ix_crawl_jobs_workspace_status", table_name="crawl_jobs")
    op.drop_index("ix_crawl_jobs_workspace_id", table_name="crawl_jobs")
    op.drop_index("ix_crawl_jobs_status", table_name="crawl_jobs")
    op.drop_index("ix_crawl_jobs_source_status", table_name="crawl_jobs")
    op.drop_index("ix_crawl_jobs_source_id", table_name="crawl_jobs")
    op.drop_index("ix_crawl_jobs_requested_by", table_name="crawl_jobs")
    op.drop_index("ix_crawl_jobs_project_id", table_name="crawl_jobs")
    op.drop_index("ix_crawl_jobs_celery_task_id", table_name="crawl_jobs")
    op.drop_table("crawl_jobs")

    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_constraint("uq_documents_project_url_hash", type_="unique")
        batch_op.drop_index("ix_documents_active_version_id")
        batch_op.drop_index("ix_documents_url_hash")
        batch_op.drop_index("ix_documents_workspace_id")
        batch_op.drop_index("ix_documents_project_id")
        batch_op.drop_constraint("fk_documents_workspace_id_workspaces", type_="foreignkey")
        batch_op.drop_constraint("fk_documents_project_id_projects", type_="foreignkey")
        batch_op.create_index("ix_documents_canonical_url", ["canonical_url"], unique=False)
        batch_op.drop_column("error_message")
        batch_op.drop_column("last_crawled_at")
        batch_op.drop_column("active_version_id")
        batch_op.drop_column("url_hash")
        batch_op.drop_column("workspace_id")
        batch_op.drop_column("project_id")

    with op.batch_alter_table("data_sources") as batch_op:
        batch_op.drop_constraint("uq_data_sources_project_url_hash", type_="unique")
        batch_op.drop_index("ix_data_sources_url_hash")
        batch_op.create_index("ix_data_sources_canonical_url", ["canonical_url"], unique=False)
        batch_op.create_unique_constraint(
            "uq_data_sources_project_canonical_url", ["project_id", "canonical_url"]
        )
        batch_op.drop_column("url_hash")
