"""Password hashing (Argon2id), JWT access tokens, and auth rate limiting."""

from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from threading import Lock
import time
from typing import Any
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Request, status
import jwt

from app.core.config import Settings
from app.core.exceptions import AppError

_password_hasher = PasswordHasher()


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    try:
        return bool(_password_hasher.verify(password_hash, plain_password))
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(
    *,
    subject: str,
    settings: Settings,
    expires_delta: timedelta | None = None,
) -> tuple[str, int]:
    """Create a signed JWT access token and return (token, expires_in_seconds)."""
    lifetime = expires_delta or timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    now = datetime.now(UTC)
    expire_at = now + lifetime
    payload: dict[str, Any] = {
        "sub": subject,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire_at.timestamp()),
    }
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, max(1, int(lifetime.total_seconds()))


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(
            "Access token has expired.",
            code="token_expired",
            status_code=status.HTTP_401_UNAUTHORIZED,
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(
            "Invalid authentication token.",
            code="invalid_token",
            status_code=status.HTTP_401_UNAUTHORIZED,
        ) from exc

    if payload.get("type") != "access" or not payload.get("sub"):
        raise AppError(
            "Invalid authentication token payload.",
            code="invalid_token",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return payload


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding window rate limiter for auth and ask endpoints."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(
        self,
        key: str,
        *,
        max_requests: int,
        window_seconds: int,
        detail_message: str = "Too many authentication attempts. Please try again shortly.",
    ) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                raise AppError(
                    detail_message,
                    code="rate_limit_exceeded",
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


auth_rate_limiter = SlidingWindowRateLimiter()
ask_rate_limiter = SlidingWindowRateLimiter()


def enforce_auth_rate_limit(request: Request, settings: Settings, action: str) -> None:
    """Rate-limit registration and login calls per client IP and action."""
    client_host = request.client.host if request.client else "unknown"
    key = f"{action}:{client_host}"
    auth_rate_limiter.check(
        key,
        max_requests=settings.AUTH_RATE_LIMIT_MAX_REQUESTS,
        window_seconds=settings.AUTH_RATE_LIMIT_WINDOW_SECONDS,
    )


def enforce_ask_rate_limit(request: Request, settings: Settings, user_id: object) -> None:
    """Rate-limit research Ask calls per authenticated user to protect local LLM resources."""
    client_host = request.client.host if request.client else "unknown"
    key = f"ask:{user_id}:{client_host}"
    ask_rate_limiter.check(
        key,
        max_requests=settings.ASK_RATE_LIMIT_PER_MINUTE,
        window_seconds=60,
        detail_message="Too many research questions sent too quickly. Please wait a moment and try again.",
    )
