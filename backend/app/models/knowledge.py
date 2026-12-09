"""DataSource and Document metadata ORM models."""

import uuid

from sqlalchemy import ForeignKey, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TimestampMixin


class DataSource(TimestampMixin, Base):
    """Registered web data source belonging to a Project."""

    __tablename__ = "data_sources"
    __table_args__ = (
        UniqueConstraint("project_id", "canonical_url", name="uq_data_sources_project_canonical_url"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(2048), index=True, nullable=False)
    domain: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")

    project = relationship("Project", back_populates="data_sources")
    documents = relationship(
        "Document",
        back_populates="data_source",
        cascade="all, delete-orphan",
    )


class Document(TimestampMixin, Base):
    """Persistent document metadata linked to a DataSource (extensible for M3+ versions/chunks)."""

    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    data_source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    canonical_url: Mapped[str] = mapped_column(String(2048), index=True, nullable=False)
    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="registered")

    data_source = relationship("DataSource", back_populates="documents")
