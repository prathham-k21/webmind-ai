"""Pydantic request and response schemas for M5 structured research reports and PDF export."""

from datetime import datetime
from typing import Annotated
import uuid

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.ask import (
    CitationValidationResponse,
    LLMMetadataResponse,
    RetrievalMetadataResponse,
)


class ReportCreateRequest(BaseModel):
    """Workspace- and project-scoped structured research report request."""

    workspace_id: uuid.UUID
    project_id: uuid.UUID
    research_objective: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=256)] | None = None
    source_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)
    use_reranker: bool | None = None


class ReportSourceItem(BaseModel):
    """Authoritative source examined summary derived from retrieved citations."""

    source_id: str
    document_id: str
    title: str
    canonical_url: str
    content_type: str
    citation_ids: list[int]
    page_numbers: list[int] = Field(default_factory=list)


class ReportFindingItem(BaseModel):
    """Grounded finding heading and citation-validated prose summary."""

    heading: str
    summary: str


class ReportEvidenceItem(BaseModel):
    """Traceable retrieved evidence passage supporting report findings."""

    citation_id: int
    chunk_id: str
    document_id: str
    document_version_id: str
    source_id: str
    canonical_url: str
    title: str
    section_heading: str | None = None
    chunk_index: int
    excerpt: str
    rrf_score: float
    content_type: str
    page_number: int | None = None
    page_numbers: list[int] = Field(default_factory=list)


class ReportReferenceItem(BaseModel):
    """Formatted reference entry linking report citations to original sources."""

    citation_id: int
    title: str
    canonical_url: str
    content_type: str
    page_label: str | None = None
    section_heading: str | None = None


class ReportResponse(BaseModel):
    """Structured research report payload persisted in PostgreSQL."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    title: str
    research_objective: str
    executive_summary: str
    sources_examined: list[ReportSourceItem]
    key_findings: list[ReportFindingItem]
    comparative_analysis: str | None = None
    evidence_and_citations: list[ReportEvidenceItem]
    limitations_and_gaps: list[str]
    conclusion: str
    references: list[ReportReferenceItem]
    insufficient_evidence: bool
    insufficient_evidence_reason: str | None = None
    citation_validation: CitationValidationResponse
    retrieval_metadata: RetrievalMetadataResponse
    llm_metadata: LLMMetadataResponse | None = None
    created_at: datetime
