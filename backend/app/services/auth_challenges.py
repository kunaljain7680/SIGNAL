"""Short-lived, purpose-bound email OTP creation and verification."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from app.core.config import settings


def _challenge_key() -> bytes:
    secret = settings.JWT_SECRET_KEY
    if not isinstance(secret, str) or len(secret) < 32:
        raise RuntimeError("JWT_SECRET_KEY must contain at least 32 characters.")
    return secret.encode("utf-8")


def generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def otp_digest(email: str, purpose: str, code: str) -> str:
    message = f"{purpose}:{email.strip().casefold()}:{code}".encode("utf-8")
    return hmac.new(_challenge_key(), message, hashlib.sha256).hexdigest()


def verify_otp_digest(email: str, purpose: str, code: str, expected_digest: str) -> bool:
    return hmac.compare_digest(otp_digest(email, purpose, code), expected_digest)


def otp_expiry(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("OTP clock must be timezone-aware.")
    return current.astimezone(timezone.utc) + timedelta(minutes=settings.AUTH_OTP_TTL_MINUTES)
