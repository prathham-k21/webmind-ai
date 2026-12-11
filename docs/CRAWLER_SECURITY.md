# WebMind AI 2.0 — Crawler Security & SSRF Policy

## 1. Threat Model

Crawling user-supplied URLs exposes the backend and Celery workers to Server-Side Request Forgery (SSRF), DNS rebinding, open redirects into internal services, and memory/CPU exhaustion from malicious or oversized payloads.

## 2. Enforced Controls (`backend/app/ingestion/crawler_policy.py`, `scraper.py`, `browser.py`)

- **Scheme & Credential Rejection:** Only `http://` and `https://` are accepted; URLs with embedded `username:password@` or binary extensions (`.exe`, `.sh`, `.zip`, etc.) are blocked.
- **Host & IP Validation:** Blocks `localhost`, `*.localhost`, `*.local`, `*.internal`, `metadata.google.internal`, and any IPv4/IPv6 (including IPv4-mapped IPv6) resolving to private, loopback, link-local (`169.254.169.254`), multicast, reserved, or unspecified ranges (`CRAWL_ALLOW_PRIVATE_NETWORKS=false` by default).
- **DNS Resolution & Redirect Re-Validation:** Resolves DNS via `socket.getaddrinfo` before fetching and disables automatic redirects (`allow_redirects=False`), re-validating every `Location` redirect hop up to `CRAWL_MAX_REDIRECTS`.
- **Playwright Route Guard:** Dynamic Chromium rendering attaches `page.route("**/*", ...)` to abort subrequests targeting private/unsafe hosts.
- **Resource Limits:** Enforces `CRAWL_REQUEST_TIMEOUT_SECONDS`, `CRAWL_PLAYWRIGHT_TIMEOUT_MS`, streaming `CRAWL_MAX_RESPONSE_BYTES`, `CRAWL_MAX_DEPTH`, `CRAWL_MAX_PAGES`, `CRAWL_DOMAIN_DELAY_SECONDS`, `CRAWL_RESPECT_ROBOTS`, and allowed `Content-Type` headers.
- **Worker-Boundary Enforcement & Prompt Isolation:** Celery tasks re-validate URLs and tenant ownership before fetching; crawled content is treated strictly as untrusted data.
