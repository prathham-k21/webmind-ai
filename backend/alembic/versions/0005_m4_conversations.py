"""Add M4.5 research_conversations and research_messages tables.

Revision ID: 0005_m4_conversations
Revises: 0004_m4_hybrid_retrieval
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0005_m4_conversations"
down_revision: str | Sequence[str] | None = "0004_m4_hybrid_retrieval"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create lightweight conversation and message tables for 4-turn follow-ups."""
    op.create_table(
        "research_conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_turn_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_research_conversations_project_id",
        "research_conversations",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        "ix_research_conversations_user_id",
        "research_conversations",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_research_conversations_workspace_id",
        "research_conversations",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        "ix_research_conversations_user_ws_proj",
        "research_conversations",
        ["user_id", "workspace_id", "project_id"],
        unique=False,
    )

    op.create_table(
        "research_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("turn_number", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "insufficient_evidence",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["research_conversations.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "conversation_id",
            "turn_number",
            "role",
            name="uq_research_messages_conv_turn_role",
        ),
    )
    op.create_index(
        "ix_research_messages_conversation_id",
        "research_messages",
        ["conversation_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop M4.5 conversation and message tables."""
    op.drop_index("ix_research_messages_conversation_id", table_name="research_messages")
    op.drop_table("research_messages")
    op.drop_index("ix_research_conversations_user_ws_proj", table_name="research_conversations")
    op.drop_index("ix_research_conversations_workspace_id", table_name="research_conversations")
    op.drop_index("ix_research_conversations_user_id", table_name="research_conversations")
    op.drop_index("ix_research_conversations_project_id", table_name="research_conversations")
    op.drop_table("research_conversations")
