"""M4.4 Grounded RAG generation and passage citation package."""

from app.rag.citations import (
    CitationItem,
    CitationValidationResult,
    ClaimCitationCheck,
    build_citations_from_passages,
    validate_citations,
)
from app.rag.service import (
    INSUFFICIENT_EVIDENCE_MESSAGE,
    GroundedRAGService,
    RAGAnswerResult,
    RAGLLMMetadata,
    RAGStreamEvent,
    build_grounded_context,
    build_grounded_prompt,
    sanitize_rag_output,
)

__all__ = [
    "CitationItem",
    "CitationValidationResult",
    "ClaimCitationCheck",
    "GroundedRAGService",
    "INSUFFICIENT_EVIDENCE_MESSAGE",
    "RAGAnswerResult",
    "RAGLLMMetadata",
    "RAGStreamEvent",
    "build_citations_from_passages",
    "build_grounded_context",
    "build_grounded_prompt",
    "sanitize_rag_output",
    "validate_citations",
]
