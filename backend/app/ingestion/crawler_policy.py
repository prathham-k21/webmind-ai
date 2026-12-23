"""SSRF protection, URL/IP validation, content-type filtering, and crawl limits."""

from collections.abc import Callable
from dataclasses import dataclass, field
import ipaddress
import socket
from urllib.parse import urlparse, urlunparse

from fastapi import status

from app.core.exceptions import AppError
from app.services.url_utils import normalize_and_validate_url

_BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
}

_BLOCKED_EXTENSIONS = (
    ".exe",
    ".dll",
    ".bat",
    ".cmd",
    ".sh",
    ".msi",
    ".bin",
    ".dmg",
    ".pkg",
    ".deb",
    ".rpm",
    ".iso",
    ".apk",
    ".jar",
    ".zip",
    ".tar",
    ".gz",
    ".7z",
)

_ALLOWED_CONTENT_TYPES = (
    "text/html",
    "application/xhtml+xml",
    "text/plain",
    "text/markdown",
    "application/xml",
    "text/xml",
)

_PDF_CONTENT_TYPES = (
    "application/pdf",
    "application/x-pdf",
)


class SSRFSecurityError(AppError):
    """Raised when a URL violates SSRF, scheme, IP, or crawl security policies."""

    def __init__(self, message: str, *, code: str = "unsafe_crawl_url") -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )


@dataclass(frozen=True)
class CrawlPolicy:
    """Bounded operational and security limits applied by the crawler."""

    max_depth: int = 2
    max_pages: int = 25
    concurrency: int = 3
    request_timeout_seconds: float = 15.0
    playwright_timeout_ms: int = 20000
    max_response_bytes: int = 5_242_880
    max_redirects: int = 5
    domain_delay_seconds: float = 0.5
    respect_robots: bool = True
    allow_private_networks: bool = False
    user_agent: str = "WebMindAI-Crawler/2.0"
    allowed_domains: frozenset[str] = field(default_factory=frozenset)
    pdf_download_enabled: bool = True
    pdf_max_download_bytes: int = 20_971_520
    pdf_download_timeout_seconds: float = 30.0
    pdf_max_pages: int = 200
    pdf_max_extracted_chars: int = 2_000_000
    pdf_max_per_crawl: int = 20


def _is_unsafe_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if an IP belongs to loopback, private, link-local, multicast, or reserved space."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    )


def validate_ip_address(ip_str: str, *, allow_private_networks: bool = False) -> None:
    """Validate a resolved or literal IP string against SSRF network rules."""
    ip_obj = ipaddress.ip_address(ip_str.split("%", 1)[0])
    if not allow_private_networks and _is_unsafe_ip(ip_obj):
        raise SSRFSecurityError(
            f"Access to non-public IP address '{ip_str}' is blocked by SSRF policy.",
            code="ssrf_blocked_ip",
        )


def is_blocked_executable_url(url: str) -> bool:
    """Reject obvious binary/executable URL paths before downloading."""
    path = urlparse(url).path.lower()
    return any(path.endswith(ext) for ext in _BLOCKED_EXTENSIONS)


def is_pdf_url_hint(url: str) -> bool:
    """Return True if URL path explicitly ends with .pdf or targets a /pdf/ document path."""
    path = urlparse(url).path.lower()
    return path.endswith(".pdf") or "/pdf/" in path or path == "/pdf"


def is_pdf_content_type(
    content_type: str | None,
    *,
    url: str | None = None,
) -> bool:
    """Identify PDF responses via MIME type or explicit .pdf URL with generic binary MIME."""
    if not content_type:
        return bool(url and is_pdf_url_hint(url))
    mime = content_type.split(";", 1)[0].strip().lower()
    if mime in _PDF_CONTENT_TYPES:
        return True
    if mime == "application/octet-stream" and url and is_pdf_url_hint(url):
        return True
    return False


def is_allowed_content_type(
    content_type: str | None,
    *,
    allow_pdf: bool = False,
    url: str | None = None,
) -> bool:
    """Verify HTTP Content-Type is a supported text/HTML/XML or enabled PDF document format."""
    if not content_type:
        return True
    mime = content_type.split(";", 1)[0].strip().lower()
    if mime in _ALLOWED_CONTENT_TYPES:
        return True
    if allow_pdf and is_pdf_content_type(content_type, url=url):
        return True
    return False


def to_fetch_url(raw_url: str) -> str:
    """Normalize scheme/host and drop fragments while preserving wire paths and trailing slashes."""
    parsed = urlparse(raw_url.strip())
    path = parsed.path or "/"
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            parsed.query,
            "",
        )
    )


def validate_safe_url(
    raw_url: str,
    *,
    allow_private_networks: bool = False,
    resolver: Callable[..., list] | None = None,
) -> tuple[str, str, str]:
    """Validate URL scheme, credentials, host, path, and resolved IPs.

    Returns (canonical_url, hostname, validated_ip).
    """
    try:
        _, canonical_url, hostname = normalize_and_validate_url(raw_url)
    except AppError as exc:
        raise SSRFSecurityError(exc.message, code="invalid_crawl_url") from exc

    parsed = urlparse(canonical_url)
    if parsed.username or parsed.password:
        raise SSRFSecurityError("URLs containing embedded credentials are not allowed.")

    if is_blocked_executable_url(canonical_url):
        raise SSRFSecurityError(
            "Executable or binary archive URLs are blocked by crawl policy.",
            code="blocked_file_type",
        )

    lowered_host = hostname.lower().rstrip(".")
    if not allow_private_networks:
        if (
            lowered_host in _BLOCKED_HOSTNAMES
            or lowered_host.endswith(".localhost")
            or lowered_host.endswith(".local")
            or lowered_host.endswith(".internal")
        ):
            raise SSRFSecurityError(
                f"Access to internal or local hostname '{hostname}' is blocked.",
                code="ssrf_blocked_host",
            )

    # Check if hostname is already an IP literal
    try:
        validate_ip_address(lowered_host, allow_private_networks=allow_private_networks)
        return canonical_url, lowered_host, lowered_host
    except ValueError:
        pass

    resolve_fn = resolver or socket.getaddrinfo
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addr_info = resolve_fn(lowered_host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFSecurityError(
            f"Unable to resolve hostname '{lowered_host}'.",
            code="dns_resolution_failed",
        ) from exc

    resolved_ips: list[str] = []
    for entry in addr_info:
        sockaddr = entry[4]
        if sockaddr:
            ip_str = str(sockaddr[0])
            validate_ip_address(ip_str, allow_private_networks=allow_private_networks)
            resolved_ips.append(ip_str)

    if not resolved_ips:
        raise SSRFSecurityError(
            f"No valid IP addresses resolved for '{lowered_host}'.",
            code="dns_resolution_failed",
        )

    return canonical_url, lowered_host, resolved_ips[0]
