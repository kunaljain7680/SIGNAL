"""Registration and login endpoints for SIGNAL."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.api.dependencies.auth import get_current_user
from app.core.security import (
    AuthenticationConfigurationError,
    create_access_token,
    hash_password,
    verify_password,
)
from app.models.career_profile import CareerProfile
from app.models.user import User
from app.schemas.auth import (
    AccessTokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)

router = APIRouter()


def _ensure_auth_configured() -> None:
    try:
        if not isinstance(settings.JWT_SECRET_KEY, str) or len(settings.JWT_SECRET_KEY) < 32:
            raise AuthenticationConfigurationError(
                "JWT_SECRET_KEY must be configured with at least 32 characters."
            )
    except AttributeError as exc:
        raise AuthenticationConfigurationError(
            "JWT_SECRET_KEY is not configured."
        ) from exc


def _token_response(user: User) -> AccessTokenResponse:
    _ensure_auth_configured()
    token = create_access_token(user.id)
    return AccessTokenResponse(
        access_token=token,
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserResponse.model_validate(user),
    )


@router.post("/register", response_model=AccessTokenResponse, status_code=201)
async def register(
    request: UserRegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        _ensure_auth_configured()
        password_hash = hash_password(request.password)
    except (AuthenticationConfigurationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE
            if isinstance(exc, AuthenticationConfigurationError)
            else status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    user = User(
        email=str(request.email).strip().casefold(),
        display_name=request.display_name,
        password_hash=password_hash,
    )
    db.add(user)
    try:
        await db.flush()
        db.add(CareerProfile(user_id=user.id))
        await db.commit()
        await db.refresh(user)
        return _token_response(user)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc


@router.post("/login", response_model=AccessTokenResponse)
async def login(
    request: UserLoginRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        _ensure_auth_configured()
    except AuthenticationConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    user = await db.scalar(
        select(User).where(
            User.email == str(request.email).strip().casefold(),
            User.is_active.is_(True),
        )
    )
    if user is None or not verify_password(request.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email or password is incorrect.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _token_response(user)


@router.get("/me", response_model=UserResponse)
async def current_user(user: User = Depends(get_current_user)):
    """Return the authenticated account for restoring a browser session."""
    return UserResponse.model_validate(user)
