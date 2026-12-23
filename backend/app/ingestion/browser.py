"""Reusable Playwright Chromium fetcher for JS-rendered pages with SSRF route guards."""

from collections.abc import Callable
import logging
import socket

from app.ingestion.crawler_policy import (
    CrawlPolicy,
    SSRFSecurityError,
    to_fetch_url,
    validate_safe_url,
)
from app.ingestion.scraper import FetchedPage

logger = logging.getLogger("webmind.ingestion.browser")


class PlaywrightBrowserFetcher:
    """Lazy, reusable Playwright Chromium fetcher closing pages/contexts/browsers reliably."""

    def __init__(
        self,
        policy: CrawlPolicy,
        *,
        resolver: Callable[..., list] | None = None,
    ) -> None:
        self.policy = policy
        self.resolver = resolver
        self._playwright = None
        self._browser = None
        self._context = None

    def _ensure_browser(self) -> None:
        if self._context is not None:
            return
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(headless=True)
        self._context = self._browser.new_context(user_agent=self.policy.user_agent)

    def close(self) -> None:
        """Reliably close context, browser, and Playwright runtime."""
        try:
            if self._context is not None:
                self._context.close()
        finally:
            self._context = None
            try:
                if self._browser is not None:
                    self._browser.close()
            finally:
                self._browser = None
                if self._playwright is not None:
                    self._playwright.stop()
                    self._playwright = None

    def __enter__(self) -> "PlaywrightBrowserFetcher":
        return self

    def __exit__(self, *_args) -> None:
        self.close()

    def fetch(self, raw_url: str) -> FetchedPage:
        """Render a dynamic page in Chromium while blocking SSRF subrequests."""
        safe_url = to_fetch_url(raw_url)
        validate_safe_url(
            safe_url,
            allow_private_networks=self.policy.allow_private_networks,
            resolver=self.resolver,
        )
        self._ensure_browser()
        assert self._context is not None

        page = self._context.new_page()

        def _route_guard(route) -> None:
            req_url = route.request.url
            try:
                validate_safe_url(
                    req_url,
                    allow_private_networks=self.policy.allow_private_networks,
                    resolver=self.resolver,
                )
            except SSRFSecurityError:
                logger.warning("Blocked unsafe browser subrequest", extra={"url": req_url})
                route.abort()
                return
            route.continue_()

        try:
            page.route("**/*", _route_guard)
            response = page.goto(
                safe_url,
                wait_until="networkidle",
                timeout=self.policy.playwright_timeout_ms,
            )
            html = page.content()
            raw_bytes = html.encode("utf-8", errors="replace")
            if len(raw_bytes) > self.policy.max_response_bytes:
                raise SSRFSecurityError(
                    f"Rendered page exceeds max size ({self.policy.max_response_bytes} bytes).",
                    code="response_too_large",
                )
            final_url = page.url or safe_url
            validate_safe_url(
                final_url,
                allow_private_networks=self.policy.allow_private_networks,
                resolver=self.resolver,
            )
            status_code = response.status if response is not None else 200
            return FetchedPage(
                requested_url=raw_url,
                final_url=final_url,
                status_code=status_code,
                content_type="text/html",
                raw_bytes=raw_bytes,
                text=html,
                extractor="playwright",
            )
        finally:
            page.close()
