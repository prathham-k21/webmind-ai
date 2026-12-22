"""Structured HTML parser extracting clean sections, headings, metadata, and links."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
import re
from typing import Any

from bs4 import BeautifulSoup

from app.ingestion.url_normalizer import resolve_internal_link

_NOISE_TAGS = ("script", "style", "noscript", "svg", "nav", "footer", "aside", "form", "button")
_NOISE_CLASS_HINTS = ("cookie", "banner", "advertisement", "ad-slot", "sidebar", "breadcrumb")


@dataclass(frozen=True)
class ParsedSection:
    """Section grouping headings with paragraphs for structure-aware chunking."""

    heading: str | None
    level: int
    paragraphs: list[str] = field(default_factory=list)
    page_number: int | None = None


@dataclass(frozen=True)
class ParsedPage:
    """Clean structured representation extracted from an HTML document."""

    title: str | None
    canonical_url: str
    content_type: str
    main_text: str
    headings: list[str]
    sections: list[ParsedSection]
    links: list[str]
    metadata: dict[str, Any]


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def needs_browser_rendering(html: str) -> bool:
    """Heuristic detecting SPA shells or JS-gated pages requiring Playwright."""
    if not html or not html.strip():
        return True

    soup = BeautifulSoup(html, "html.parser")
    script_count = len(soup.find_all("script"))
    for tag in soup(list(_NOISE_TAGS)):
        tag.decompose()
    visible_text = _normalize_ws(soup.get_text(separator=" "))

    lowered = html.lower()
    spa_markers = ('id="root"', "id='root'", 'id="app"', "id='app'", "id=\"__next\"", "enable javascript")
    if len(visible_text) < 120 and (script_count >= 2 or any(m in lowered for m in spa_markers)):
        return True
    return False


def parse_html_content(
    html: str,
    *,
    source_url: str,
    content_type: str = "text/html",
    allowed_domains: frozenset[str] | set[str] = frozenset(),
    extractor: str = "requests_bs4",
) -> ParsedPage:
    """Extract clean title, sections, headings, links, and metadata from HTML."""
    soup = BeautifulSoup(html, "html.parser")

    raw_title = soup.title.string if soup.title and soup.title.string else None
    title = _normalize_ws(raw_title) if raw_title else None

    canonical_tag = soup.find("link", rel=lambda v: v and "canonical" in str(v).lower())
    canonical_href = canonical_tag.get("href") if canonical_tag else None
    canonical_url = (
        resolve_internal_link(source_url, str(canonical_href), allowed_domains)
        if canonical_href
        else None
    ) or source_url

    meta_description = None
    desc_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.IGNORECASE)})
    if desc_tag and desc_tag.get("content"):
        meta_description = _normalize_ws(str(desc_tag["content"]))

    language = soup.html.get("lang") if soup.html and soup.html.get("lang") else None

    # Extract internal links before stripping navigation/noise containers
    links: list[str] = []
    seen_links: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        resolved = resolve_internal_link(source_url, str(anchor["href"]), allowed_domains)
        if resolved and resolved not in seen_links:
            seen_links.add(resolved)
            links.append(resolved)

    for tag in soup(list(_NOISE_TAGS)):
        tag.decompose()

    for el in list(soup.find_all(True)):
        if getattr(el, "attrs", None) is None:
            continue
        classes = " ".join(str(c) for c in (el.get("class") or [])).lower()
        el_id = str(el.get("id") or "").lower()
        if any(hint in classes or hint in el_id for hint in _NOISE_CLASS_HINTS):
            el.decompose()

    root = soup.find("main") or soup.find("article") or soup.body or soup

    headings: list[str] = []
    sections: list[ParsedSection] = []
    current_heading: str | None = title
    current_level = 1
    current_paragraphs: list[str] = []
    seen_paragraphs: set[str] = set()

    for elem in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "pre", "blockquote"]):
        text = _normalize_ws(elem.get_text(separator=" "))
        if not text:
            continue

        if elem.name in ("h1", "h2", "h3", "h4"):
            if current_paragraphs:
                sections.append(
                    ParsedSection(
                        heading=current_heading,
                        level=current_level,
                        paragraphs=current_paragraphs,
                    )
                )
                current_paragraphs = []
            current_heading = text
            current_level = int(elem.name[1])
            headings.append(text)
        else:
            if len(text.split()) < 3 and elem.name == "li":
                continue
            if text not in seen_paragraphs:
                seen_paragraphs.add(text)
                current_paragraphs.append(text)

    if current_paragraphs or (current_heading and not sections):
        sections.append(
            ParsedSection(
                heading=current_heading,
                level=current_level,
                paragraphs=current_paragraphs,
            )
        )

    main_blocks: list[str] = []
    for sec in sections:
        if sec.heading:
            main_blocks.append(sec.heading)
        main_blocks.extend(sec.paragraphs)
    main_text = "\n\n".join(main_blocks).strip()

    if not main_text:
        fallback_text = _normalize_ws(root.get_text(separator=" "))
        if fallback_text:
            main_text = fallback_text
            sections = [ParsedSection(heading=title, level=1, paragraphs=[fallback_text])]

    return ParsedPage(
        title=title,
        canonical_url=canonical_url,
        content_type=content_type,
        main_text=main_text,
        headings=headings,
        sections=sections,
        links=links,
        metadata={
            "description": meta_description,
            "language": str(language) if language else None,
            "extractor": extractor,
            "extracted_at": datetime.now(UTC).isoformat(),
            "heading_count": len(headings),
        },
    )
