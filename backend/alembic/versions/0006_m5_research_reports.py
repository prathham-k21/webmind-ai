"""Add M5 research_reports table for grounded report persistence and PDF export.

Revision ID: 0006_m5_research_reports
Revises: 0005_m4_conversations
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_m5_research_reports"
down_revision: str | Sequence[str] | None = "0005_m4_conversations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create minimal research_reports table scoped to user, workspace, and project."""
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
    op.create_table(
        "research_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("research_objective", sa.Text(), nullable=False),
        sa.Column("insufficient_evidence", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("report_data", json_type, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_research_reports_user_id", "research_reports", ["user_id"], unique=False)
    op.create_index(
        "ix_research_reports_workspace_id", "research_reports", ["workspace_id"], unique=False
    )
    op.create_index("ix_research_reports_project_id", "research_reports", ["project_id"], unique=False)
    op.create_index(
        "ix_research_reports_ws_proj_created",
        "research_reports",
        ["workspace_id", "project_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop research_reports table cleanly."""
    op.drop_index("ix_research_reports_ws_proj_created", table_name="research_reports")
    op.drop_index("ix_research_reports_project_id", table_name="research_reports")
    op.drop_index("ix_research_reports_workspace_id", table_name="research_reports")
    op.drop_index("ix_research_reports_user_id", table_name="research_reports")
    op.drop_table("research_reports")
