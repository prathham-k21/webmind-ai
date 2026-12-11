"""URL normalization, tracking-param stripping, and domain-scoped link resolution."""

from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from app.services.url_utils import compute_url_hash, normalize_and_validate_url

_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAM_NAMES = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid"})


def normalize_crawl_url(raw_url: str) -> tuple[str, str, str]:
    """Normalize a crawl URL and return (canonical_url, url_hash, domain)."""
    _, canonical, domain = normalize_and_validate_url(raw_url)
    parsed = urlparse(canonical)

    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith(_TRACKING_PARAM_PREFIXES)
        and k.lower() not in _TRACKING_PARAM_NAMES
    ]
    cleaned = urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            "",
            urlencode(filtered_query, doseq=True),
            "",
        )
    )
    return cleaned, compute_url_hash(cleaned), domain


def is_domain_allowed(domain: str, allowed_domains: frozenset[str] | set[str]) -> bool:
    """Check whether domain matches an approved domain (exact or subdomain)."""
    if not allowed_domains:
        return True
    normalized = domain.lower().rstrip(".")
    return any(
        normalized == allowed.lower() or normalized.endswith(f".{allowed.lower()}")
        for allowed in allowed_domains
    )


def resolve_internal_link(
    base_url: str,
    href: str,
    allowed_domains: frozenset[str] | set[str],
) -> str | None:
    """Resolve an anchor href relative to base_url and keep only approved HTTP(S) domains."""
    trimmed = href.strip()
    if not trimmed or trimmed.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None

    joined = urljoin(base_url, trimmed)
    try:
        canonical, _, domain = normalize_crawl_url(joined)
    except Exception:
        return None

    if not is_domain_allowed(domain, allowed_domains):
        return None
    return canonical
