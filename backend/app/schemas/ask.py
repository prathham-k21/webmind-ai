"""Pydantic request and response schemas for M4.5 grounded Ask & follow-up endpoints."""

from datetime import datetime
from typing import Annotated, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class AskRequest(BaseModel):
    """Workspace- and project-scoped research question payload."""

    workspace_id: uuid.UUID
    project_id: uuid.UUID
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    conversation_id: uuid.UUID | None = None
    source_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)
    use_reranker: bool | None = None


class CitationResponse(BaseModel):
    """Traceable source citation returned to API consumers."""

    citation_id: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: uuid.UUID
    source_id: uuid.UUID
    canonical_url: str
    title: str
    section_heading: str | None = None
    chunk_index: int
    excerpt: str
    rrf_score: float
    dense_score: float | None = None
    bm25_score: float | None = None
    rerank_score: float | None = None
    page_number: int | None = None
    page_numbers: list[int] = Field(default_factory=list)


class CitationValidationResponse(BaseModel):
    """Diagnostic citation coverage and heuristic overlap summary."""

    valid_citation_ids: list[int]
    invalid_citation_ids: list[int]
    total_claims: int
    cited_claims: int
    citation_coverage: float
    mean_lexical_overlap: float | None = None
    has_invalid_citations: bool


class RetrievalMetadataResponse(BaseModel):
    """Non-sensitive retrieval counts, timings, and reranker status."""

    dense_candidate_count: int
    sparse_candidate_count: int
    unique_candidate_count: int
    final_candidate_count: int
    dropped_invalid_count: int
    reranker_enabled: bool
    reranker_applied: bool
    reranker_status: Literal["applied", "bypassed", "fallback_rrf", "empty"]
    total_latency_ms: float


class LLMMetadataResponse(BaseModel):
    """Non-sensitive local/configured LLM inference telemetry."""

    provider: str
    model: str
    latency_ms: float | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class AskResponse(BaseModel):
    """Complete grounded answer, citations, validation summary, and conversation turn info."""

    answer: str
    citations: list[CitationResponse]
    insufficient_evidence: bool
    insufficient_evidence_reason: str | None = None
    citation_validation: CitationValidationResponse
    conversation_id: uuid.UUID
    turn_number: int = Field(ge=1)
    remaining_turns: int | None = None
    retrieval_metadata: RetrievalMetadataResponse
    llm_metadata: LLMMetadataResponse | None = None


class ConversationMessageRead(BaseModel):
    """Persisted user question or assistant answer message in a ResearchConversation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    turn_number: int
    role: Literal["user", "assistant"]
    content: str
    insufficient_evidence: bool
    created_at: datetime


class ConversationDetailResponse(BaseModel):
    """Persisted conversation metadata and ordered message history for UI reload."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    user_turn_count: int
    messages: list[ConversationMessageRead]
    created_at: datetime
    updated_at: datetime
