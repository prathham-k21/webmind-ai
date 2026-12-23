"""Bounded, page-aware text extraction and validation for ingested PDF documents."""

from dataclasses import dataclass
from datetime import UTC, datetime
import io
import os
import re
from typing import Any
from urllib.parse import unquote, urlparse

from pypdf import PdfReader

from app.core.exceptions import AppError
from app.ingestion.parser import ParsedPage, ParsedSection

_PDF_MAGIC = b"%PDF-"
_HTML_SNIFF_PREFIXES = (
    b"<!doctype",
    b"<html",
    b"<head",
    b"<body",
    b"<?xml",
    b"<script",
)


class PDFExtractionError(AppError):
    """Raised when a downloaded PDF fails signature, encryption, corruption, or text checks."""

    def __init__(self, message: str, *, code: str = "pdf_extraction_failed") -> None:
        super().__init__(
            message,
            code=code,
            status_code=422,
        )


@dataclass(frozen=True, slots=True)
class PDFPageText:
    """Extracted and normalized text for a single 1-based PDF page."""

    page_number: int
    text: str


@dataclass(frozen=True, slots=True)
class PDFExtractionResult:
    """Structured output of bounded, page-aware PDF extraction."""

    title: str | None
    pages: tuple[PDFPageText, ...]
    page_count: int
    extracted_page_count: int
    empty_page_numbers: tuple[int, ...]
    total_extracted_chars: int
    truncated_pages: bool
    truncated_chars: bool
    requires_ocr: bool
    metadata: dict[str, Any]


def validate_pdf_signature(raw_bytes: bytes) -> None:
    """Verify binary bytes begin with %PDF- and reject HTML/XML disguised as PDF."""
    if not raw_bytes:
        raise PDFExtractionError(
            "Downloaded PDF payload is empty.",
            code="invalid_pdf_signature",
        )

    head = raw_bytes[:1024]
    stripped = head.lstrip(b" \t\r\n\x00\xef\xbb\xbf")
    lowered = stripped.lower()

    if not stripped.startswith(_PDF_MAGIC):
        if lowered.startswith(_HTML_SNIFF_PREFIXES) or b"<html" in lowered[:256]:
            raise PDFExtractionError(
                "Response returned HTML/XML content instead of a valid PDF.",
                code="pdf_disguised_html",
            )
        raise PDFExtractionError(
            "Downloaded content does not contain a valid %PDF- file signature.",
            code="invalid_pdf_signature",
        )


def _normalize_pdf_page_text(raw_text: str) -> str:
    """Clean control characters and normalize whitespace while preserving paragraphs."""
    cleaned = (raw_text or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in cleaned.split("\n")]
    normalized = "\n".join(lines)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def _clean_metadata_value(value: object) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value).replace("\x00", "")).strip()
    return text or None


def _derive_pdf_title(reader: PdfReader, source_url: str) -> str | None:
    """Use embedded PDF document title when available, else URL filename fallback."""
    meta = getattr(reader, "metadata", None)
    if meta is not None:
        raw_title = getattr(meta, "title", None)
        cleaned = _clean_metadata_value(raw_title)
        if cleaned:
            return cleaned[:512]

    path = urlparse(source_url).path
    filename = unquote(os.path.basename(path)).strip()
    if filename:
        return filename[:512]
    return "PDF Document"


def extract_pdf_pages(
    raw_bytes: bytes,
    *,
    source_url: str,
    max_pages: int = 200,
    max_extracted_chars: int = 2_000_000,
) -> PDFExtractionResult:
    """Extract normalized page-numbered text from a bounded text-based PDF."""
    if max_pages < 1:
        raise ValueError("max_pages must be at least 1.")
    if max_extracted_chars < 1:
        raise ValueError("max_extracted_chars must be at least 1.")

    validate_pdf_signature(raw_bytes)

    try:
        reader = PdfReader(io.BytesIO(raw_bytes), strict=False)
    except Exception as exc:
        raise PDFExtractionError(
            f"Unable to parse PDF structure: {exc}",
            code="pdf_corrupted",
        ) from exc

    try:
        if getattr(reader, "is_encrypted", False):
            # Some public PDFs apply owner permission flags with an empty user password.
            decrypt_status = reader.decrypt("")
            if decrypt_status == 0:
                raise PDFExtractionError(
                    "Encrypted or password-protected PDF cannot be extracted.",
                    code="pdf_encrypted",
                )
        total_pages = len(reader.pages)
    except PDFExtractionError:
        raise
    except Exception as exc:
        msg = str(exc).lower()
        code = "pdf_encrypted" if "encrypt" in msg or "decrypt" in msg else "pdf_corrupted"
        raise PDFExtractionError(
            f"Failed to read PDF pages: {exc}",
            code=code,
        ) from exc

    if total_pages == 0:
        raise PDFExtractionError(
            "PDF contains zero pages.",
            code="pdf_corrupted",
        )

    truncated_pages = total_pages > max_pages
    truncated_chars = False
    pages_to_scan = reader.pages[:max_pages]

    extracted_pages: list[PDFPageText] = []
    empty_pages: list[int] = []
    total_chars = 0

    for page_idx, page in enumerate(pages_to_scan, start=1):
        try:
            raw_page_text = page.extract_text() or ""
        except Exception as exc:
            msg = str(exc).lower()
            if "decrypt" in msg or "encrypt" in msg or "password" in msg:
                raise PDFExtractionError(
                    "Encrypted or password-protected PDF cannot be extracted.",
                    code="pdf_encrypted",
                ) from exc
            raise PDFExtractionError(
                f"Failed to extract text from PDF page {page_idx}: {exc}",
                code="pdf_corrupted",
            ) from exc

        normalized = _normalize_pdf_page_text(raw_page_text)
        if not normalized:
            empty_pages.append(page_idx)
            continue

        remaining = max_extracted_chars - total_chars
        if remaining <= 0:
            truncated_chars = True
            break

        if len(normalized) > remaining:
            normalized = normalized[:remaining].rstrip()
            truncated_chars = True
            if not normalized:
                break

        extracted_pages.append(PDFPageText(page_number=page_idx, text=normalized))
        total_chars += len(normalized)
        if total_chars >= max_extracted_chars:
            truncated_chars = truncated_chars or (page_idx < len(pages_to_scan))
            break

    if not extracted_pages:
        raise PDFExtractionError(
            "PDF contains no extractable text (likely scanned or image-only PDF requiring OCR).",
            code="pdf_scanned_no_text",
        )

    meta = getattr(reader, "metadata", None)
    pdf_meta: dict[str, str] = {}
    if meta is not None:
        for attr_name in ("author", "subject", "creator", "producer"):
            val = _clean_metadata_value(getattr(meta, attr_name, None))
            if val:
                pdf_meta[attr_name] = val[:512]

    title = _derive_pdf_title(reader, source_url)
    return PDFExtractionResult(
        title=title,
        pages=tuple(extracted_pages),
        page_count=total_pages,
        extracted_page_count=len(extracted_pages),
        empty_page_numbers=tuple(empty_pages),
        total_extracted_chars=total_chars,
        truncated_pages=truncated_pages,
        truncated_chars=truncated_chars,
        requires_ocr=False,
        metadata=pdf_meta,
    )


def parse_pdf_content(
    raw_bytes: bytes,
    *,
    source_url: str,
    max_pages: int = 200,
    max_extracted_chars: int = 2_000_000,
    extractor: str = "pypdf",
) -> ParsedPage:
    """Extract PDF bytes into a page-structured ParsedPage ready for existing chunking."""
    extraction = extract_pdf_pages(
        raw_bytes,
        source_url=source_url,
        max_pages=max_pages,
        max_extracted_chars=max_extracted_chars,
    )

    sections: list[ParsedSection] = []
    headings: list[str] = []
    main_blocks: list[str] = []
    for page in extraction.pages:
        heading = f"Page {page.page_number}"
        headings.append(heading)
        paragraphs = [p.strip() for p in page.text.split("\n\n") if p.strip()]
        sections.append(
            ParsedSection(
                heading=heading,
                level=2,
                paragraphs=paragraphs or [page.text],
                page_number=page.page_number,
            )
        )
        main_blocks.append(f"{heading}\n\n{page.text}")

    return ParsedPage(
        title=extraction.title,
        canonical_url=source_url,
        content_type="application/pdf",
        main_text="\n\n".join(main_blocks),
        headings=headings,
        sections=sections,
        links=[],
        metadata={
            "source_pdf_url": source_url,
            "page_count": extraction.page_count,
            "extracted_page_count": extraction.extracted_page_count,
            "empty_page_numbers": list(extraction.empty_page_numbers),
            "file_size_bytes": len(raw_bytes),
            "total_extracted_chars": extraction.total_extracted_chars,
            "truncated_pages": extraction.truncated_pages,
            "truncated_chars": extraction.truncated_chars,
            "requires_ocr": extraction.requires_ocr,
            "extraction_status": "extracted",
            "extractor": extractor,
            "extracted_at": datetime.now(UTC).isoformat(),
            "pdf_metadata": extraction.metadata,
        },
    )
