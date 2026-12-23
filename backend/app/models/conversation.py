"""Lightweight conversation and turn persistence models for M4.5 Ask follow-ups."""

from datetime import datetime
import uuid

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TimestampMixin


class ResearchConversation(TimestampMixin, Base):
    """Lightweight workspace- and user-scoped Q&A conversation with bounded LLM context."""

    __tablename__ = "research_conversations"
    __table_args__ = (
        Index(
            "ix_research_conversations_user_ws_proj",
            "user_id",
            "workspace_id",
            "project_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_turn_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    messages = relationship(
        "ResearchMessage",
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ResearchMessage.turn_number, ResearchMessage.created_at",
    )


class ResearchMessage(Base):
    """One persisted user question or assistant answer turn in a ResearchConversation."""

    __tablename__ = "research_messages"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id",
            "turn_number",
            "role",
            name="uq_research_messages_conv_turn_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    turn_number: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    insufficient_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    conversation = relationship("ResearchConversation", back_populates="messages")
