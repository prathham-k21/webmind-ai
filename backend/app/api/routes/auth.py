"""User registration, login, and current-user endpoints."""

import logging

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.security import (
    create_access_token,
    enforce_auth_rate_limit,
    hash_password,
    verify_password,
)
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import (
    TokenResponse,
    UserLoginRequest,
    UserRead,
    UserRegisterRequest,
)

logger = logging.getLogger("webmind.auth")

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
def register_user(
    payload: UserRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserRead:
    """Create a user with Argon2id password hashing."""
    enforce_auth_rate_limit(request, settings, "register")

    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise AppError(
            "An account with this email already exists.",
            code="email_already_registered",
            status_code=status.HTTP_409_CONFLICT,
        )

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            "An account with this email already exists.",
            code="email_already_registered",
            status_code=status.HTTP_409_CONFLICT,
        ) from exc

    db.refresh(user)
    logger.info("User registered", extra={"user_id": str(user.id)})
    return UserRead.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate user and issue JWT access token",
)
def login_user(
    payload: UserLoginRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    """Verify credentials and return a signed JWT access token."""
    enforce_auth_rate_limit(request, settings, "login")

    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise AppError(
            "Invalid email or password.",
            code="invalid_credentials",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    if not user.is_active:
        raise AppError(
            "User account is inactive.",
            code="user_inactive",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    token, expires_in = create_access_token(subject=str(user.id), settings=settings)
    logger.info("User authenticated", extra={"user_id": str(user.id)})
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=UserRead.model_validate(user),
    )


@router.get("/me", response_model=UserRead, summary="Return authenticated user profile")
def read_current_user(current_user: User = Depends(get_current_user)) -> UserRead:
    """Return the currently authenticated user without exposing sensitive fields."""
    return UserRead.model_validate(current_user)
