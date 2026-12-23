"""Safe static HTTP fetcher with SSRF redirect re-validation and response-size caps."""

from collections.abc import Callable
from dataclasses import dataclass
import socket
from urllib.parse import urljoin

from fastapi import status
import requests

from app.core.exceptions import AppError
from app.ingestion.crawler_policy import (
    CrawlPolicy,
    SSRFSecurityError,
    is_allowed_content_type,
    is_pdf_content_type,
    is_pdf_url_hint,
    to_fetch_url,
    validate_safe_url,
)
from app.ingestion.pdf_extractor import validate_pdf_signature


@dataclass(frozen=True)
class FetchedPage:
    """Raw HTTP/rendered page payload returned by a fetcher."""

    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    raw_bytes: bytes
    text: str
    extractor: str


class StaticPageFetcher:
    """Requests-based HTTP fetcher enforcing timeouts, redirect SSRF checks, and size limits."""

    def __init__(
        self,
        policy: CrawlPolicy,
        *,
        session: requests.Session | None = None,
        resolver: Callable[..., list] | None = None,
    ) -> None:
        self.policy = policy
        self._owns_session = session is None
        self.session = session or requests.Session()
        self.resolver = resolver

    def close(self) -> None:
        """Close owned HTTP session."""
        if self._owns_session:
            self.session.close()

    def __enter__(self) -> "StaticPageFetcher":
        return self

    def __exit__(self, *_args) -> None:
        self.close()

    def fetch(self, raw_url: str) -> FetchedPage:
        """Fetch a URL safely with manual redirect validation and byte-size cap."""
        current_url = to_fetch_url(raw_url)
        validate_safe_url(
            current_url,
            allow_private_networks=self.policy.allow_private_networks,
            resolver=self.resolver,
        )

        headers = {
            "User-Agent": self.policy.user_agent,
            "Accept": (
                "text/html,application/xhtml+xml,application/pdf,"
                "text/plain,application/xml;q=0.9,*/*;q=0.8"
            ),
        }

        for hop in range(self.policy.max_redirects + 1):
            request_timeout = (
                self.policy.pdf_download_timeout_seconds
                if (self.policy.pdf_download_enabled and is_pdf_url_hint(current_url))
                else self.policy.request_timeout_seconds
            )
            try:
                response = self.session.get(
                    current_url,
                    headers=headers,
                    timeout=(request_timeout, request_timeout),
                    allow_redirects=False,
                    stream=True,
                )
            except requests.Timeout as exc:
                raise AppError(
                    f"Request timed out after {request_timeout}s for {current_url}.",
                    code="crawl_timeout",
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                ) from exc
            except requests.RequestException as exc:
                raise AppError(
                    f"HTTP request failed for {current_url}: {exc}",
                    code="crawl_http_error",
                    status_code=status.HTTP_502_BAD_GATEWAY,
                ) from exc

            try:
                location_header = next(
                    (v for k, v in response.headers.items() if k.lower() == "location"),
                    None,
                )
                if 300 <= response.status_code < 400 and location_header:
                    if hop >= self.policy.max_redirects:
                        raise SSRFSecurityError(
                            f"Exceeded maximum redirects ({self.policy.max_redirects}).",
                            code="too_many_redirects",
                        )
                    next_target = to_fetch_url(urljoin(current_url, location_header))
                    validate_safe_url(
                        next_target,
                        allow_private_networks=self.policy.allow_private_networks,
                        resolver=self.resolver,
                    )
                    current_url = next_target
                    continue

                if response.status_code >= 400:
                    raise AppError(
                        f"Upstream returned HTTP {response.status_code} for {current_url}.",
                        code="crawl_upstream_error",
                        status_code=status.HTTP_502_BAD_GATEWAY,
                    )

                content_type = str(response.headers.get("Content-Type", "text/html"))
                is_pdf_response = self.policy.pdf_download_enabled and (
                    is_pdf_content_type(content_type, url=current_url)
                    or is_pdf_url_hint(current_url)
                )
                if not is_allowed_content_type(
                    content_type,
                    allow_pdf=self.policy.pdf_download_enabled,
                    url=current_url,
                ):
                    raise SSRFSecurityError(
                        f"Unsupported Content-Type '{content_type}' rejected by crawl policy.",
                        code="unsupported_content_type",
                    )

                max_bytes = (
                    self.policy.pdf_max_download_bytes
                    if is_pdf_response
                    else self.policy.max_response_bytes
                )
                content_length = response.headers.get("Content-Length")
                if content_length is not None:
                    try:
                        if int(content_length) > max_bytes:
                            raise SSRFSecurityError(
                                f"Response exceeds maximum allowed size ({max_bytes} bytes).",
                                code="response_too_large",
                            )
                    except ValueError:
                        pass

                chunks: list[bytes] = []
                total_bytes = 0
                signature_verified = False
                for chunk in response.iter_content(chunk_size=16384):
                    if not chunk:
                        continue
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise SSRFSecurityError(
                            f"Response exceeded maximum allowed size ({max_bytes} bytes).",
                            code="response_too_large",
                        )
                    chunks.append(chunk)
                    if is_pdf_response and not signature_verified and total_bytes >= 1024:
                        validate_pdf_signature(b"".join(chunks))
                        signature_verified = True

                raw_bytes = b"".join(chunks)
                if is_pdf_response:
                    if not signature_verified:
                        validate_pdf_signature(raw_bytes)
                    return FetchedPage(
                        requested_url=raw_url,
                        final_url=current_url,
                        status_code=response.status_code,
                        content_type="application/pdf",
                        raw_bytes=raw_bytes,
                        text="",
                        extractor="pdf_download",
                    )

                encoding = response.encoding or "utf-8"
                text = raw_bytes.decode(encoding, errors="replace")
                return FetchedPage(
                    requested_url=raw_url,
                    final_url=current_url,
                    status_code=response.status_code,
                    content_type=content_type.split(";", 1)[0].strip().lower(),
                    raw_bytes=raw_bytes,
                    text=text,
                    extractor="requests_bs4",
                )
            finally:
                response.close()

        raise SSRFSecurityError("Redirect handling terminated unexpectedly.")

    def fetch_text_optional(self, raw_url: str) -> str | None:
        """Fetch auxiliary text (robots.txt / sitemap.xml), returning None on failure."""
        try:
            return self.fetch(raw_url).text
        except Exception:
            return None
