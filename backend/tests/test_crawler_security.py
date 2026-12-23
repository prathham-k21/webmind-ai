"""Tests for crawler SSRF security, redirects, size caps, robots, sitemap, and parsing."""

import socket

import pytest
import requests

from app.ingestion.crawler import WebsiteCrawler
from app.ingestion.crawler_policy import CrawlPolicy, SSRFSecurityError, validate_safe_url
from app.ingestion.parser import needs_browser_rendering, parse_html_content
from app.ingestion.scraper import StaticPageFetcher


def _public_resolver(_host, port, type=None):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _private_resolver(_host, port, type=None):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))]


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "http://localhost:8000/admin",
        "http://127.0.0.1:11434/api/tags",
        "http://[::1]/secret",
        "http://[::ffff:127.0.0.1]/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://10.1.2.3/internal",
        "http://192.168.1.1/",
        "file:///etc/passwd",
        "ftp://example.com/archive",
        "http://user:pass@example.com/",
        "https://example.com/installer.exe",
    ],
)
def test_ssrf_blocks_unsafe_urls(unsafe_url: str):
    with pytest.raises(SSRFSecurityError):
        validate_safe_url(unsafe_url, resolver=_public_resolver)


def test_ssrf_blocks_dns_resolving_to_private_ip():
    with pytest.raises(SSRFSecurityError) as exc_info:
        validate_safe_url("https://rebind.example.com/docs", resolver=_private_resolver)
    assert exc_info.value.code == "ssrf_blocked_ip"


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        chunks: list[bytes] | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}
        self._chunks = chunks or [b"<html><body><h1>Title</h1><p>Hello world text here.</p></body></html>"]
        self.encoding = "utf-8"

    def iter_content(self, chunk_size: int = 16384):
        yield from self._chunks

    def close(self):
        return None


class _FakeSession:
    def __init__(self, routes: dict[str, _FakeResponse | Exception]) -> None:
        self.routes = routes
        self.requested_urls: list[str] = []

    def get(self, url: str, **_kwargs):
        self.requested_urls.append(url)
        res = self.routes.get(url)
        if isinstance(res, Exception):
            raise res
        if res is None:
            return _FakeResponse(status_code=404)
        return res


def test_redirect_to_private_ip_is_blocked():
    policy = CrawlPolicy(max_redirects=3)
    session = _FakeSession(
        {
            "https://public.example.com/": _FakeResponse(
                status_code=302,
                headers={"Location": "http://169.254.169.254/latest/meta-data/"},
            )
        }
    )
    fetcher = StaticPageFetcher(policy, session=session, resolver=_public_resolver)  # type: ignore[arg-type]
    with pytest.raises(SSRFSecurityError):
        fetcher.fetch("https://public.example.com/")


def test_redirect_adding_trailing_slash_succeeds():
    policy = CrawlPolicy(max_redirects=5)
    session = _FakeSession(
        {
            "https://public.example.com/download": _FakeResponse(
                status_code=301,
                headers={"Location": "/download/"},
            ),
            "https://public.example.com/download/": _FakeResponse(
                status_code=200,
                headers={"Content-Type": "text/html"},
                chunks=[b"<html><body><h1>Downloads</h1></body></html>"],
            ),
        }
    )
    fetcher = StaticPageFetcher(policy, session=session, resolver=_public_resolver)  # type: ignore[arg-type]
    page = fetcher.fetch("https://public.example.com/download")
    assert page.status_code == 200
    assert page.final_url == "https://public.example.com/download/"
    assert len(session.requested_urls) == 2


def test_oversized_response_and_unsupported_content_type_rejected():
    policy = CrawlPolicy(max_response_bytes=100)
    fetcher_big = StaticPageFetcher(
        policy,
        session=_FakeSession(
            {"https://big.example.com/": _FakeResponse(chunks=[b"x" * 60, b"y" * 60])}
        ),  # type: ignore[arg-type]
        resolver=_public_resolver,
    )
    with pytest.raises(SSRFSecurityError) as exc_big:
        fetcher_big.fetch("https://big.example.com/")
    assert exc_big.value.code == "response_too_large"

    fetcher_bin = StaticPageFetcher(
        policy,
        session=_FakeSession(
            {
                "https://bin.example.com/": _FakeResponse(
                    headers={"Content-Type": "application/octet-stream"}
                )
            }
        ),  # type: ignore[arg-type]
        resolver=_public_resolver,
    )
    with pytest.raises(SSRFSecurityError) as exc_ct:
        fetcher_bin.fetch("https://bin.example.com/")
    assert exc_ct.value.code == "unsupported_content_type"


def test_timeout_produces_clean_error():
    policy = CrawlPolicy(request_timeout_seconds=1.0)
    fetcher = StaticPageFetcher(
        policy,
        session=_FakeSession({"https://slow.example.com/": requests.Timeout("timed out")}),  # type: ignore[arg-type]
        resolver=_public_resolver,
    )
    with pytest.raises(Exception) as exc_info:
        fetcher.fetch("https://slow.example.com/")
    assert getattr(exc_info.value, "code", None) == "crawl_timeout"


def test_html_parser_and_spa_detection():
    spa_html = '<html><body><div id="root"></div><script src="a.js"></script><script src="b.js"></script></body></html>'
    assert needs_browser_rendering(spa_html) is True

    rich_html = """
    <html lang="en">
      <head>
        <title>WebMind Architecture</title>
        <link rel="canonical" href="https://docs.example.com/arch" />
        <meta name="description" content="System design overview" />
      </head>
      <body>
        <nav><a href="/login">Log In</a></nav>
        <main>
          <h1>Core Pipeline</h1>
          <p>WebMind extracts structured content from web pages safely and reliably.</p>
          <h2>Vector Storage</h2>
          <p>Qdrant stores embeddings partitioned by workspace identifiers.</p>
          <a href="/guide">Internal Guide</a>
          <a href="https://external.other.com/out">External Link</a>
        </main>
        <footer>Copyright 2026</footer>
      </body>
    </html>
    """
    assert needs_browser_rendering(rich_html) is False
    parsed = parse_html_content(
        rich_html,
        source_url="https://docs.example.com/arch",
        allowed_domains=frozenset({"docs.example.com"}),
    )
    assert parsed.title == "WebMind Architecture"
    assert "Core Pipeline" in parsed.headings
    assert "Vector Storage" in parsed.headings
    assert len(parsed.sections) == 2
    assert "https://docs.example.com/guide" in parsed.links
    assert all("external.other.com" not in link for link in parsed.links)


def test_domain_crawl_respects_robots_sitemap_depth_and_limits():
    routes = {
        "https://docs.example.com/robots.txt": _FakeResponse(
            headers={"Content-Type": "text/plain"},
            chunks=[b"User-agent: *\nDisallow: /private\n"],
        ),
        "https://docs.example.com/sitemap.xml": _FakeResponse(
            headers={"Content-Type": "application/xml"},
            chunks=[
                b"<urlset><url><loc>https://docs.example.com/from-sitemap</loc></url></urlset>"
            ],
        ),
        "https://docs.example.com/": _FakeResponse(
            chunks=[
                b"<html><head><title>Home</title></head><body><h1>Home</h1>"
                b"<p>Welcome to the documentation portal for WebMind AI.</p>"
                b"<a href='/page-1?utm_source=test'>Page 1</a>"
                b"<a href='/private/secret'>Private</a>"
                b"</body></html>"
            ]
        ),
        "https://docs.example.com/from-sitemap": _FakeResponse(
            chunks=[
                b"<html><head><title>Sitemap</title></head><body><h1>Sitemap Page</h1>"
                b"<p>Discovered from XML sitemap cleanly.</p></body></html>"
            ]
        ),
        "https://docs.example.com/page-1": _FakeResponse(
            chunks=[
                b"<html><head><title>Page 1</title></head><body><h1>Page One</h1>"
                b"<p>Linked internal page content with enough words to index.</p></body></html>"
            ]
        ),
    }
    policy = CrawlPolicy(
        max_depth=1,
        max_pages=5,
        domain_delay_seconds=0.0,
        respect_robots=True,
    )
    fetcher = StaticPageFetcher(policy, session=_FakeSession(routes), resolver=_public_resolver)  # type: ignore[arg-type]
    crawler = WebsiteCrawler(
        policy=policy,
        static_fetcher=fetcher,
        enable_playwright_fallback=False,
    )
    summary = crawler.crawl("https://docs.example.com/", crawl_mode="domain")

    urls = {p.canonical_url for p in summary.pages}
    assert "https://docs.example.com/" in urls
    assert "https://docs.example.com/from-sitemap" in urls
    assert "https://docs.example.com/page-1" in urls
    assert "https://docs.example.com/private/secret" in summary.errors


class _FakeBrowserFetcher:
    def __init__(self) -> None:
        self.called_urls: list[str] = []

    def fetch(self, raw_url: str):
        from app.ingestion.scraper import FetchedPage

        self.called_urls.append(raw_url)
        html = (
            "<html><head><title>SPA Rendered</title></head>"
            "<body><h1>Rendered App</h1>"
            "<p>Hydrated content rendered after JavaScript execution.</p></body></html>"
        )
        return FetchedPage(
            requested_url=raw_url,
            final_url=raw_url,
            status_code=200,
            content_type="text/html",
            raw_bytes=html.encode("utf-8"),
            text=html,
            extractor="playwright",
        )


def test_spa_triggers_playwright_fallback_and_respects_page_cap():
    routes = {
        "https://spa.example.com/": _FakeResponse(
            chunks=[
                b'<html><body><div id="root"></div><script src="/a.js"></script><script src="/b.js"></script></body></html>'
            ]
        ),
    }
    policy = CrawlPolicy(max_depth=1, max_pages=1, domain_delay_seconds=0.0, respect_robots=False)
    fetcher = StaticPageFetcher(policy, session=_FakeSession(routes), resolver=_public_resolver)  # type: ignore[arg-type]
    browser = _FakeBrowserFetcher()
    crawler = WebsiteCrawler(
        policy=policy,
        static_fetcher=fetcher,
        browser_fetcher=browser,  # type: ignore[arg-type]
        enable_playwright_fallback=True,
    )
    summary = crawler.crawl("https://spa.example.com/", crawl_mode="single")
    assert browser.called_urls == ["https://spa.example.com/"]
    assert len(summary.pages) == 1
    assert summary.pages[0].fetched.extractor == "playwright"
    assert "Hydrated content rendered" in summary.pages[0].parsed.main_text
