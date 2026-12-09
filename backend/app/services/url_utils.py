"""URL validation and canonicalization helpers for data source registration."""

from urllib.parse import urlparse, urlunparse

from fastapi import status

from app.core.exceptions import AppError


def normalize_and_validate_url(raw_url: str) -> tuple[str, str, str]:
    """Validate an HTTP(S) URL and return (original_trimmed_url, canonical_url, domain)."""
    trimmed = raw_url.strip()
    parsed = urlparse(trimmed)

    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise AppError(
            "URL must be a valid http:// or https:// web address.",
            code="invalid_source_url",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise AppError(
            "URL must contain a valid hostname.",
            code="invalid_source_url",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    canonical = urlunparse((scheme, netloc, path, "", parsed.query, ""))
    return trimmed, canonical, hostname
