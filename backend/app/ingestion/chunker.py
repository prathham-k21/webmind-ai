"""Structure-aware chunker preserving headings, paragraphs, sentences, and metadata."""

from dataclasses import dataclass
import hashlib
import re
from typing import Any
import uuid

from app.ingestion.parser import ParsedPage, ParsedSection

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def estimate_token_count(text: str) -> int:
    """Deterministic lightweight token estimate (word count * 1.3 heuristic)."""
    words = len(text.split())
    if words == 0:
        return 0
    return max(1, int(round(words * 1.3)))


@dataclass(frozen=True)
class ChunkDraft:
    """Chunk produced prior to PostgreSQL persistence."""

    chunk_index: int
    text: str
    token_count: int
    content_hash: str
    metadata: dict[str, Any]


class StructureAwareChunker:
    """Splits parsed documents along section, paragraph, and sentence boundaries."""

    def __init__(self, *, chunk_size_tokens: int = 350, overlap_tokens: int = 50) -> None:
        if overlap_tokens >= chunk_size_tokens:
            raise ValueError("overlap_tokens must be smaller than chunk_size_tokens.")
        self.chunk_size_tokens = chunk_size_tokens
        self.overlap_tokens = overlap_tokens

    def _split_long_paragraph(self, paragraph: str) -> list[str]:
        """Split a paragraph along sentence boundaries if it exceeds chunk_size_tokens."""
        if estimate_token_count(paragraph) <= self.chunk_size_tokens:
            return [paragraph]

        sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(paragraph) if s.strip()]
        if len(sentences) <= 1:
            # Hard word-window fallback only if a single unbroken sentence exceeds limit
            words = paragraph.split()
            max_words = max(10, int(self.chunk_size_tokens / 1.3))
            return [
                " ".join(words[i : i + max_words])
                for i in range(0, len(words), max_words)
            ]

        parts: list[str] = []
        current: list[str] = []
        current_tokens = 0
        for sentence in sentences:
            sent_tokens = estimate_token_count(sentence)
            if current and current_tokens + sent_tokens > self.chunk_size_tokens:
                parts.append(" ".join(current))
                current = [sentence]
                current_tokens = sent_tokens
            else:
                current.append(sentence)
                current_tokens += sent_tokens
        if current:
            parts.append(" ".join(current))
        return parts

    def _carry_overlap(self, units: list[str]) -> list[str]:
        """Retain trailing paragraph/sentence units up to overlap_tokens."""
        if self.overlap_tokens <= 0 or not units:
            return []
        retained: list[str] = []
        tokens = 0
        for unit in reversed(units):
            unit_tokens = estimate_token_count(unit)
            if tokens + unit_tokens > self.overlap_tokens and retained:
                break
            retained.insert(0, unit)
            tokens += unit_tokens
            if tokens >= self.overlap_tokens:
                break
        return retained

    def chunk_parsed_page(
        self,
        parsed: ParsedPage,
        *,
        document_id: uuid.UUID,
        document_version_id: uuid.UUID,
        version_number: int,
    ) -> list[ChunkDraft]:
        """Produce ordered, metadata-enriched chunks from a ParsedPage."""
        sections = parsed.sections or [
            ParsedSection(heading=parsed.title, level=1, paragraphs=[parsed.main_text])
        ]

        drafts: list[ChunkDraft] = []
        chunk_idx = 0

        for section in sections:
            units: list[str] = []
            for para in section.paragraphs:
                cleaned = para.strip()
                if cleaned:
                    units.extend(self._split_long_paragraph(cleaned))

            if not units:
                continue

            current_units: list[str] = []
            current_tokens = 0

            for unit in units:
                unit_tokens = estimate_token_count(unit)
                if current_units and current_tokens + unit_tokens > self.chunk_size_tokens:
                    body = "\n\n".join(current_units)
                    chunk_text = (
                        f"{section.heading}\n\n{body}"
                        if section.heading and not body.startswith(section.heading)
                        else body
                    )
                    drafts.append(
                        self._make_draft(
                            chunk_index=chunk_idx,
                            text=chunk_text,
                            section=section,
                            parsed=parsed,
                            document_id=document_id,
                            document_version_id=document_version_id,
                            version_number=version_number,
                        )
                    )
                    chunk_idx += 1
                    overlap_units = self._carry_overlap(current_units)
                    current_units = overlap_units + [unit]
                    current_tokens = sum(estimate_token_count(u) for u in current_units)
                else:
                    current_units.append(unit)
                    current_tokens += unit_tokens

            if current_units:
                body = "\n\n".join(current_units)
                chunk_text = (
                    f"{section.heading}\n\n{body}"
                    if section.heading and not body.startswith(section.heading)
                    else body
                )
                drafts.append(
                    self._make_draft(
                        chunk_index=chunk_idx,
                        text=chunk_text,
                        section=section,
                        parsed=parsed,
                        document_id=document_id,
                        document_version_id=document_version_id,
                        version_number=version_number,
                    )
                )
                chunk_idx += 1

        return drafts

    @staticmethod
    def _make_draft(
        *,
        chunk_index: int,
        text: str,
        section: ParsedSection,
        parsed: ParsedPage,
        document_id: uuid.UUID,
        document_version_id: uuid.UUID,
        version_number: int,
    ) -> ChunkDraft:
        metadata: dict[str, Any] = {
            "document_id": str(document_id),
            "document_version_id": str(document_version_id),
            "version_number": version_number,
            "source_title": parsed.title,
            "canonical_url": parsed.canonical_url,
            "section_heading": section.heading,
            "heading_level": section.level,
        }
        if section.page_number is not None:
            metadata["page_number"] = section.page_number
            metadata["page_numbers"] = [section.page_number]
        return ChunkDraft(
            chunk_index=chunk_index,
            text=text,
            token_count=estimate_token_count(text),
            content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            metadata=metadata,
        )
