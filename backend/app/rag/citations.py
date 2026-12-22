"""Citation representation, inline reference parsing, and lexical grounding heuristics."""

from collections.abc import Sequence
from dataclasses import dataclass
import re
import uuid

from app.retrieval.types import RetrievedPassage

_INLINE_CITATION_RE = re.compile(r"\[(\d+)\]")
_CLAIM_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_EXCERPT_MAX_CHARS = 280

# Common English function words excluded from heuristic lexical overlap scoring
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "their",
        "there",
        "these",
        "this",
        "to",
        "was",
        "were",
        "will",
        "with",
    }
)


@dataclass(frozen=True, slots=True)
class CitationItem:
    """Typed citation record binding a 1-based reference ID to a retrieved passage."""

    citation_id: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: uuid.UUID
    source_id: uuid.UUID
    canonical_url: str
    title: str
    section_heading: str | None
    chunk_index: int
    excerpt: str
    rrf_score: float
    dense_score: float | None = None
    bm25_score: float | None = None
    rerank_score: float | None = None
    page_number: int | None = None
    page_numbers: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class ClaimCitationCheck:
    """Per-sentence heuristic citation coverage and lexical overlap diagnostics."""

    sentence: str
    cited_ids: tuple[int, ...]
    invalid_ids: tuple[int, ...]
    is_cited: bool
    lexical_overlap_score: float | None


@dataclass(frozen=True, slots=True)
class CitationValidationResult:
    """Validation diagnostics separating ID validity, coverage, and lexical heuristics.

    Limitations:
    - Sentence/claim splitting uses regex punctuation/newline rules, not semantic parsing.
    - Lexical overlap measures shared non-stopword tokens between a sentence and cited
      passages; it is an informational heuristic and NEVER proves factual entailment.
    """

    valid_citation_ids: tuple[int, ...]
    invalid_citation_ids: tuple[int, ...]
    cited_citations: tuple[CitationItem, ...]
    total_claims: int
    cited_claims: int
    citation_coverage: float
    mean_lexical_overlap: float | None
    claim_checks: tuple[ClaimCitationCheck, ...]
    has_invalid_citations: bool
    sanitized_answer: str


def _make_excerpt(text_value: str, max_chars: int = _EXCERPT_MAX_CHARS) -> str:
    collapsed = " ".join((text_value or "").split())
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[: max_chars - 3].rstrip() + "..."


def build_citations_from_passages(
    passages: Sequence[RetrievedPassage],
    *,
    excerpt_chars: int = _EXCERPT_MAX_CHARS,
) -> tuple[CitationItem, ...]:
    """Build stable 1-based CitationItem tuples matching retrieved passage order."""
    items: list[CitationItem] = []
    for idx, passage in enumerate(passages, start=1):
        rrf_val = float(
            passage.rrf_score if passage.rrf_score is not None else passage.score
        )
        meta = passage.chunk_metadata or {}
        raw_page = meta.get("page_number")
        page_number = (
            raw_page
            if isinstance(raw_page, int) and not isinstance(raw_page, bool) and raw_page > 0
            else None
        )
        raw_pages = meta.get("page_numbers")
        page_numbers: tuple[int, ...] = ()
        if isinstance(raw_pages, (list, tuple)):
            valid_pages = [
                p
                for p in raw_pages
                if isinstance(p, int) and not isinstance(p, bool) and p > 0
            ]
            page_numbers = tuple(dict.fromkeys(valid_pages))
        if not page_numbers and page_number is not None:
            page_numbers = (page_number,)
        elif page_number is None and page_numbers:
            page_number = page_numbers[0]
        items.append(
            CitationItem(
                citation_id=idx,
                chunk_id=passage.chunk_id,
                document_id=passage.document_id,
                document_version_id=passage.document_version_id,
                source_id=passage.source_id,
                canonical_url=passage.canonical_url,
                title=passage.title,
                section_heading=passage.section_heading,
                chunk_index=passage.chunk_index,
                excerpt=_make_excerpt(passage.text, max_chars=excerpt_chars),
                rrf_score=rrf_val,
                dense_score=passage.dense_score,
                bm25_score=passage.bm25_score,
                rerank_score=passage.rerank_score,
                page_number=page_number,
                page_numbers=page_numbers,
            )
        )
    return tuple(items)


def _content_tokens(text_value: str) -> set[str]:
    cleaned = _INLINE_CITATION_RE.sub(" ", text_value.lower())
    return {tok for tok in _TOKEN_RE.findall(cleaned) if tok and tok not in _STOPWORDS}


def _split_heuristic_claims(answer_text: str) -> list[str]:
    """Split generated prose into heuristic claim units for citation-coverage checks."""
    claims: list[str] = []
    for part in _CLAIM_SPLIT_RE.split((answer_text or "").strip()):
        cleaned = part.strip().lstrip("-* ").strip()
        if not cleaned:
            continue
        # Ignore headings or fragments with zero alphanumeric words
        if not _TOKEN_RE.search(_INLINE_CITATION_RE.sub("", cleaned)):
            continue
        claims.append(cleaned)
    return claims


def validate_citations(
    *,
    answer_text: str,
    citations: Sequence[CitationItem],
    passage_texts_by_id: dict[int, str],
) -> CitationValidationResult:
    """Validate inline citations ([1], [2], [1][2]) cleanly against supplied passages.

    Policy:
    - Unknown/fabricated IDs (<1 or >len(citations)) are recorded in invalid_citation_ids
      and stripped in sanitized_answer; they are never silently remapped.
    - Valid citation IDs are NEVER discarded because of low lexical overlap.
    """
    valid_ids_set = {c.citation_id for c in citations}
    citations_by_id = {c.citation_id: c for c in citations}

    all_found = [int(match.group(1)) for match in _INLINE_CITATION_RE.finditer(answer_text or "")]
    valid_seen = sorted({cid for cid in all_found if cid in valid_ids_set})
    invalid_seen = sorted({cid for cid in all_found if cid not in valid_ids_set})

    # Strip unknown citation tags from sanitized_answer without disturbing valid ones
    invalid_set = set(invalid_seen)

    def _strip_invalid(match: re.Match[str]) -> str:
        cid = int(match.group(1))
        return "" if cid in invalid_set else match.group(0)

    sanitized = _INLINE_CITATION_RE.sub(_strip_invalid, answer_text or "")
    sanitized = re.sub(r"[ \t]{2,}", " ", sanitized)
    sanitized = re.sub(r" +([.,;:!?])", r"\1", sanitized).strip()

    passage_tokens_by_id = {
        cid: _content_tokens(text_val) for cid, text_val in passage_texts_by_id.items()
    }

    claims = _split_heuristic_claims(answer_text)
    claim_checks: list[ClaimCitationCheck] = []
    overlap_scores: list[float] = []

    for claim in claims:
        raw_ids = [int(m.group(1)) for m in _INLINE_CITATION_RE.finditer(claim)]
        claim_valid = tuple(dict.fromkeys(cid for cid in raw_ids if cid in valid_ids_set))
        claim_invalid = tuple(dict.fromkeys(cid for cid in raw_ids if cid not in valid_ids_set))
        is_cited = len(claim_valid) > 0

        overlap_score: float | None = None
        if is_cited:
            claim_tokens = _content_tokens(claim)
            if claim_tokens:
                evidence_tokens: set[str] = set()
                for cid in claim_valid:
                    evidence_tokens |= passage_tokens_by_id.get(cid, set())
                overlap_score = len(claim_tokens & evidence_tokens) / len(claim_tokens)
                overlap_scores.append(overlap_score)

        claim_checks.append(
            ClaimCitationCheck(
                sentence=claim,
                cited_ids=claim_valid,
                invalid_ids=claim_invalid,
                is_cited=is_cited,
                lexical_overlap_score=overlap_score,
            )
        )

    total_claims = len(claim_checks)
    cited_claims = sum(1 for c in claim_checks if c.is_cited)
    coverage = (cited_claims / total_claims) if total_claims > 0 else 0.0
    mean_overlap = (
        (sum(overlap_scores) / len(overlap_scores)) if overlap_scores else None
    )

    cited_citations = tuple(citations_by_id[cid] for cid in valid_seen)

    return CitationValidationResult(
        valid_citation_ids=tuple(valid_seen),
        invalid_citation_ids=tuple(invalid_seen),
        cited_citations=cited_citations,
        total_claims=total_claims,
        cited_claims=cited_claims,
        citation_coverage=round(coverage, 4),
        mean_lexical_overlap=round(mean_overlap, 4) if mean_overlap is not None else None,
        claim_checks=tuple(claim_checks),
        has_invalid_citations=len(invalid_seen) > 0,
        sanitized_answer=sanitized,
    )
