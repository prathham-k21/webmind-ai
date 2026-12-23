"""Domain and single-URL website crawler coordinating policy, fetchers, and parsing."""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
import logging
import time
from urllib.parse import urlparse

from app.ingestion.browser import PlaywrightBrowserFetcher
from app.ingestion.crawler_policy import (
    CrawlPolicy,
    is_pdf_content_type,
    is_pdf_url_hint,
)
from app.ingestion.parser import ParsedPage, needs_browser_rendering, parse_html_content
from app.ingestion.pdf_extractor import parse_pdf_content
from app.ingestion.robots import RobotsPolicyCache
from app.ingestion.scraper import FetchedPage, StaticPageFetcher
from app.ingestion.sitemap import discover_sitemap_urls
from app.ingestion.url_normalizer import is_domain_allowed, normalize_crawl_url

logger = logging.getLogger("webmind.ingestion.crawler")


@dataclass(frozen=True)
class CrawledDocumentResult:
    """Single crawled page artifact produced by WebsiteCrawler."""

    url: str
    canonical_url: str
    url_hash: str
    domain: str
    depth: int
    fetched: FetchedPage
    parsed: ParsedPage


@dataclass(frozen=True)
class CrawlExecutionSummary:
    """Aggregate crawl output including succeeded pages and per-URL errors."""

    pages: list[CrawledDocumentResult]
    errors: dict[str, str]
    discovered_count: int
    cancelled: bool = False


class WebsiteCrawler:
    """Policy-enforced website crawler supporting static and Playwright extraction."""

    def __init__(
        self,
        *,
        policy: CrawlPolicy,
        static_fetcher: StaticPageFetcher,
        browser_fetcher: PlaywrightBrowserFetcher | None = None,
        enable_playwright_fallback: bool = True,
    ) -> None:
        self.policy = policy
        self.static_fetcher = static_fetcher
        self.browser_fetcher = browser_fetcher
        self.enable_playwright_fallback = enable_playwright_fallback
        self._last_domain_request: dict[str, float] = {}

    def _respect_domain_delay(self, domain: str) -> None:
        delay = self.policy.domain_delay_seconds
        if delay <= 0:
            return
        last = self._last_domain_request.get(domain)
        if last is not None:
            remaining = delay - (time.monotonic() - last)
            if remaining > 0:
                time.sleep(remaining)
        self._last_domain_request[domain] = time.monotonic()

    def _fetch_with_fallback(self, url: str) -> FetchedPage:
        fetched = self.static_fetcher.fetch(url)
        if (
            self.enable_playwright_fallback
            and self.browser_fetcher is not None
            and "html" in fetched.content_type
            and needs_browser_rendering(fetched.text)
        ):
            try:
                return self.browser_fetcher.fetch(fetched.final_url)
            except Exception as exc:
                logger.warning(
                    "Playwright rendering failed; falling back to static content",
                    extra={"url": fetched.final_url, "error": str(exc)},
                )
        return fetched

    def crawl(
        self,
        seed_url: str,
        *,
        crawl_mode: str = "single",
        should_cancel: Callable[[], bool] | None = None,
        on_progress: Callable[[int, int, int], None] | None = None,
    ) -> CrawlExecutionSummary:
        """Crawl a single URL or bounded domain graph respecting robots and depth limits."""
        canonical_seed, seed_hash, seed_domain = normalize_crawl_url(seed_url)
        allowed_domains = self.policy.allowed_domains or frozenset({seed_domain})

        robots = RobotsPolicyCache(
            user_agent=self.policy.user_agent,
            fetch_text=self.static_fetcher.fetch_text_optional,
            respect_robots=self.policy.respect_robots,
        )

        queue: deque[tuple[str, int]] = deque([(canonical_seed, 0)])
        seen_hashes: set[str] = {seed_hash}

        if crawl_mode == "domain" and self.policy.max_depth >= 1:
            sitemap_urls = discover_sitemap_urls(
                canonical_seed,
                fetch_text=self.static_fetcher.fetch_text_optional,
                allowed_domains=allowed_domains,
                max_urls=self.policy.max_pages,
            )
            for sm_url in sitemap_urls:
                _, sm_hash, _ = normalize_crawl_url(sm_url)
                if sm_hash not in seen_hashes:
                    seen_hashes.add(sm_hash)
                    queue.append((sm_url, 1))

        results: list[CrawledDocumentResult] = []
        errors: dict[str, str] = {}
        cancelled = False
        pdf_count = 0

        max_pages = 1 if crawl_mode == "single" else self.policy.max_pages
        max_attempts = 1 if crawl_mode == "single" else max_pages * 3

        while queue and len(results) < max_pages and (len(results) + len(errors)) < max_attempts:
            if should_cancel and should_cancel():
                cancelled = True
                break

            target_url, depth = queue.popleft()
            target_domain = (urlparse(target_url).hostname or "").lower()
            if not is_domain_allowed(target_domain, allowed_domains):
                continue

            if is_pdf_url_hint(target_url):
                if not self.policy.pdf_download_enabled:
                    errors[target_url] = "PDF downloads are disabled by crawl policy."
                    if on_progress:
                        on_progress(len(seen_hashes), len(results), len(errors))
                    continue
                if pdf_count >= self.policy.pdf_max_per_crawl:
                    errors[target_url] = (
                        f"Skipped PDF: reached per-crawl PDF limit ({self.policy.pdf_max_per_crawl})."
                    )
                    if on_progress:
                        on_progress(len(seen_hashes), len(results), len(errors))
                    continue

            if not robots.is_allowed(target_url):
                errors[target_url] = "Blocked by robots.txt policy."
                if on_progress:
                    on_progress(len(seen_hashes), len(results), len(errors))
                continue

            self._respect_domain_delay(target_domain)

            try:
                fetched = self._fetch_with_fallback(target_url)
                final_canonical, final_hash, final_domain = normalize_crawl_url(fetched.final_url)
                if is_pdf_content_type(fetched.content_type, url=final_canonical):
                    if not self.policy.pdf_download_enabled:
                        raise ValueError("PDF downloads are disabled by crawl policy.")
                    if pdf_count >= self.policy.pdf_max_per_crawl:
                        raise ValueError(
                            f"Skipped PDF: reached per-crawl PDF limit ({self.policy.pdf_max_per_crawl})."
                        )
                    pdf_count += 1
                    parsed = parse_pdf_content(
                        fetched.raw_bytes,
                        source_url=final_canonical,
                        max_pages=self.policy.pdf_max_pages,
                        max_extracted_chars=self.policy.pdf_max_extracted_chars,
                    )
                else:
                    parsed = parse_html_content(
                        fetched.text,
                        source_url=final_canonical,
                        content_type=fetched.content_type,
                        allowed_domains=allowed_domains,
                        extractor=fetched.extractor,
                    )
                results.append(
                    CrawledDocumentResult(
                        url=target_url,
                        canonical_url=final_canonical,
                        url_hash=final_hash,
                        domain=final_domain,
                        depth=depth,
                        fetched=fetched,
                        parsed=parsed,
                    )
                )

                if crawl_mode == "domain" and depth < self.policy.max_depth:
                    prioritized_links = sorted(
                        parsed.links,
                        key=lambda link: 0 if is_pdf_url_hint(link) else 1,
                    )
                    for link in prioritized_links:
                        if not self.policy.pdf_download_enabled and is_pdf_url_hint(link):
                            continue
                        if len(seen_hashes) >= max_pages * 3:
                            break
                        link_canonical, link_hash, _ = normalize_crawl_url(link)
                        if link_hash not in seen_hashes:
                            seen_hashes.add(link_hash)
                            queue.append((link_canonical, depth + 1))
            except Exception as exc:
                errors[target_url] = str(exc)

            if on_progress:
                on_progress(len(seen_hashes), len(results), len(errors))

        return CrawlExecutionSummary(
            pages=results,
            errors=errors,
            discovered_count=len(seen_hashes),
            cancelled=cancelled,
        )
