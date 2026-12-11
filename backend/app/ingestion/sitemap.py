"""XML sitemap discovery and safe URL extraction."""

from collections.abc import Callable
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from app.ingestion.url_normalizer import is_domain_allowed, normalize_crawl_url


def parse_sitemap_xml(
    xml_text: str,
    *,
    allowed_domains: frozenset[str] | set[str],
    max_urls: int = 100,
) -> tuple[list[str], list[str]]:
    """Extract (page_urls, child_sitemap_urls) from XML without XXE evaluation."""
    soup = BeautifulSoup(xml_text, "html.parser")
    child_sitemaps: list[str] = []
    page_urls: list[str] = []

    for sitemap_tag in soup.find_all("sitemap"):
        loc = sitemap_tag.find("loc")
        if loc and loc.text:
            try:
                canonical, _, domain = normalize_crawl_url(loc.text)
                if is_domain_allowed(domain, allowed_domains):
                    child_sitemaps.append(canonical)
            except Exception:
                continue

    for url_tag in soup.find_all("url"):
        if len(page_urls) >= max_urls:
            break
        loc = url_tag.find("loc")
        if loc and loc.text:
            try:
                canonical, _, domain = normalize_crawl_url(loc.text)
                if is_domain_allowed(domain, allowed_domains):
                    page_urls.append(canonical)
            except Exception:
                continue

    return page_urls, child_sitemaps


def discover_sitemap_urls(
    seed_url: str,
    *,
    fetch_text: Callable[[str], str | None],
    allowed_domains: frozenset[str] | set[str],
    max_urls: int = 50,
) -> list[str]:
    """Discover candidate URLs from /sitemap.xml (supporting 1-level sitemap index)."""
    parsed = urlparse(seed_url)
    root_sitemap = f"{parsed.scheme}://{parsed.netloc}/sitemap.xml"
    xml_text = fetch_text(root_sitemap)
    if not xml_text:
        return []

    discovered, child_sitemaps = parse_sitemap_xml(
        xml_text, allowed_domains=allowed_domains, max_urls=max_urls
    )
    for child_url in child_sitemaps[:5]:
        if len(discovered) >= max_urls:
            break
        child_xml = fetch_text(child_url)
        if not child_xml:
            continue
        child_urls, _ = parse_sitemap_xml(
            child_xml,
            allowed_domains=allowed_domains,
            max_urls=max_urls - len(discovered),
        )
        discovered.extend(child_urls)

    # Deduplicate preserving order
    return list(dict.fromkeys(discovered))[:max_urls]
