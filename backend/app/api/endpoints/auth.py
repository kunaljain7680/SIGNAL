"""Registration, email verification, login and password recovery endpoints."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    AuthenticationConfigurationError,
    create_access_token,
    hash_password,
    verify_password,
)
from app.models.auth_email_challenge import AuthEmailChallenge
from app.models.career_profile import CareerProfile
from app.models.user import User
from app.schemas.auth import (
    AccessTokenResponse,
    EmailCodeRequest,
    EmailOnlyRequest,
    MessageResponse,
    PasswordResetConfirmRequest,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from app.services.auth_challenges import generate_otp, otp_digest, otp_expiry, verify_otp_digest
from app.services.email_delivery import email_delivery_configured, send_auth_code

logger = logging.getLogger(__name__)
router = APIRouter()

VERIFY_EMAIL = "verify_email"
RESET_PASSWORD = "reset_password"
GENERIC_RESET_MESSAGE = "If an eligible account exists, a password-reset code may be sent. Requests are limited to one per minute."


def _ensure_auth_configured() -> None:
    try:
        if not isinstance(settings.JWT_SECRET_KEY, str) or len(settings.JWT_SECRET_KEY) < 32:
            raise AuthenticationConfigurationError(
                "JWT_SECRET_KEY must be configured with at least 32 characters."
            )
    except AttributeError as exc:
        raise AuthenticationConfigurationError("JWT_SECRET_KEY is not configured.") from exc


def _ensure_email_delivery() -> None:
    if not email_delivery_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery is not configured. Set SMTP_HOST and SMTP_FROM_EMAIL, then configure the SMTP credentials privately.",
        )


def _token_response(user: User) -> AccessTokenResponse:
    _ensure_auth_configured()
    token = create_access_token(user.id, token_version=user.token_version)
    return AccessTokenResponse(
        access_token=token,
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=UserResponse.model_validate(user),
    )


async def _issue_challenge(
    db: AsyncSession,
    user: User,
    purpose: str,
) -> tuple[str | None, int]:
    """Persist a fresh challenge unless the resend cooldown is still active."""
    now = datetime.now(timezone.utc)
    latest = await db.scalar(
        select(AuthEmailChallenge)
        .where(
            AuthEmailChallenge.user_id == user.id,
            AuthEmailChallenge.purpose == purpose,
        )
        .order_by(AuthEmailChallenge.created_at.desc(), AuthEmailChallenge.id.desc())
        .limit(1)
        .with_for_update()
    )
    if latest is not None:
        created_at = latest.created_at
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        wait_seconds = settings.AUTH_OTP_RESEND_SECONDS - int(
            (now - created_at.astimezone(timezone.utc)).total_seconds()
        )
        if wait_seconds > 0:
            return None, wait_seconds

    active = await db.scalars(
        select(AuthEmailChallenge)
        .where(
            AuthEmailChallenge.user_id == user.id,
            AuthEmailChallenge.purpose == purpose,
            AuthEmailChallenge.consumed_at.is_(None),
        )
        .with_for_update()
    )
    for challenge in active:
        challenge.consumed_at = now

    code = generate_otp()
    db.add(
        AuthEmailChallenge(
            user_id=user.id,
            purpose=purpose,
            code_hash=otp_digest(user.email, purpose, code),
            expires_at=otp_expiry(now),
            attempt_count=0,
            consumed_at=None,
            created_at=now,
        )
    )
    return code, 0


async def _check_challenge(
    db: AsyncSession,
    user: User,
    purpose: str,
    code: str,
) -> bool:
    now = datetime.now(timezone.utc)
    challenge = await db.scalar(
        select(AuthEmailChallenge)
        .where(
            AuthEmailChallenge.user_id == user.id,
            AuthEmailChallenge.purpose == purpose,
            AuthEmailChallenge.consumed_at.is_(None),
        )
        .order_by(AuthEmailChallenge.created_at.desc(), AuthEmailChallenge.id.desc())
        .limit(1)
        .with_for_update()
    )
    if challenge is None:
        return False

    expires_at = challenge.expires_at
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at.astimezone(timezone.utc) <= now:
        challenge.consumed_at = now
        await db.commit()
        return False

    if challenge.attempt_count >= settings.AUTH_OTP_MAX_ATTEMPTS:
        challenge.consumed_at = now
        await db.commit()
        return False

    if not verify_otp_digest(user.email, purpose, code, challenge.code_hash):
        challenge.attempt_count += 1
        if challenge.attempt_count >= settings.AUTH_OTP_MAX_ATTEMPTS:
            challenge.consumed_at = now
        await db.commit()
        return False

    challenge.consumed_at = now
    return True


@router.post("/register", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED)
async def register(
    request: UserRegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    _ensure_auth_configured()
    _ensure_email_delivery()
    try:
        password_hash = hash_password(request.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    user = User(
        email=str(request.email).strip().casefold(),
        display_name=request.display_name,
        password_hash=password_hash,
        email_verified=False,
    )
    db.add(user)
    try:
        await db.flush()
        db.add(CareerProfile(user_id=user.id))
        code, _ = await _issue_challenge(db, user, VERIFY_EMAIL)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Sign in or request a verification code.",
        ) from exc

    try:
        await send_auth_code(user.email, code or "", VERIFY_EMAIL)
    except RuntimeError as exc:
        logger.warning("Verification email could not be sent for a pending account.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Your account is saved but the verification email could not be sent. Use Resend code after the cooldown.",
        ) from exc
    return MessageResponse(message="Account created. Enter the six-digit code sent to your email to activate your account.")


@router.post("/verify-email", response_model=AccessTokenResponse)
async def verify_email(
    request: EmailCodeRequest,
    db: AsyncSession = Depends(get_db),
):
    _ensure_auth_configured()
    user = await db.scalar(
        select(User).where(
            User.email == str(request.email).strip().casefold(),
            User.is_active.is_(True),
        )
    )
    if user is None or user.email_verified:
        raise HTTPException(status_code=400, detail="The verification code is invalid or expired.")

    valid = await _check_challenge(db, user, VERIFY_EMAIL, request.code)
    if not valid:
        raise HTTPException(status_code=400, detail="The verification code is invalid, expired or has reached its attempt limit.")

    user.email_verified = True
    profile = await db.scalar(select(CareerProfile).where(CareerProfile.user_id == user.id))
    if profile is None:
        db.add(CareerProfile(user_id=user.id))
    await db.commit()
    await db.refresh(user)
    return _token_response(user)


@router.post("/resend-verification", response_model=MessageResponse)
async def resend_verification(
    request: EmailOnlyRequest,
    db: AsyncSession = Depends(get_db),
):
    _ensure_email_delivery()
    user = await db.scalar(
        select(User).where(
            User.email == str(request.email).strip().casefold(),
            User.is_active.is_(True),
        )
    )
    if user is not None and not user.email_verified:
        code, wait_seconds = await _issue_challenge(db, user, VERIFY_EMAIL)
        if code:
            await db.commit()
            try:
                await send_auth_code(user.email, code, VERIFY_EMAIL)
            except RuntimeError:
                logger.warning("Verification resend failed; response remains account-neutral.")
        elif wait_seconds:
            await db.rollback()
    return MessageResponse(message="If the account needs verification, a code may be sent. Requests are limited to one per minute.")


@router.post("/password-reset/request", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED)
async def request_password_reset(
    request: EmailOnlyRequest,
    db: AsyncSession = Depends(get_db),
):
    _ensure_email_delivery()
    user = await db.scalar(
        select(User).where(
            User.email == str(request.email).strip().casefold(),
            User.is_active.is_(True),
            User.email_verified.is_(True),
        )
    )
    if user is not None:
        code, wait_seconds = await _issue_challenge(db, user, RESET_PASSWORD)
        if code:
            await db.commit()
            try:
                await send_auth_code(user.email, code, RESET_PASSWORD)
            except RuntimeError:
                logger.warning("Password-reset email delivery failed; response remains account-neutral.")
        elif wait_seconds:
            await db.rollback()
    return MessageResponse(message=GENERIC_RESET_MESSAGE)


@router.post("/password-reset/confirm", response_model=MessageResponse)
async def confirm_password_reset(
    request: PasswordResetConfirmRequest,
    db: AsyncSession = Depends(get_db),
):
    _ensure_auth_configured()
    try:
        encoded_password = hash_password(request.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    user = await db.scalar(
        select(User)
        .where(
            User.email == str(request.email).strip().casefold(),
            User.is_active.is_(True),
            User.email_verified.is_(True),
        )
        .with_for_update()
    )
    if user is None:
        raise HTTPException(status_code=400, detail="The reset code is invalid or expired.")

    valid = await _check_challenge(db, user, RESET_PASSWORD, request.code)
    if not valid:
        raise HTTPException(status_code=400, detail="The reset code is invalid, expired or has reached its attempt limit.")

    user.password_hash = encoded_password
    user.token_version += 1
    await db.commit()
    return MessageResponse(message="Password updated. Sign in again with your new password.")


@router.post("/login", response_model=AccessTokenResponse)
async def login(
    request: UserLoginRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        _ensure_auth_configured()
    except AuthenticationConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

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
    if not user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Verify your email address before signing in. Request a new verification code if needed.",
        )
    return _token_response(user)


@router.get("/me", response_model=UserResponse)
async def current_user(user: User = Depends(get_current_user)):
    """Return the authenticated account for restoring a browser session."""
    return UserResponse.model_validate(user)
