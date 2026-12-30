"""Password hashing and short-lived JWT helpers for SIGNAL user accounts."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import settings


_password_hasher = PasswordHasher()


class AuthenticationConfigurationError(RuntimeError):
    pass


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")
    if not any(ch.islower() for ch in password):
        raise ValueError("Password must contain a lowercase letter.")
    if not any(ch.isupper() for ch in password):
        raise ValueError("Password must contain an uppercase letter.")
    if not any(ch.isdigit() for ch in password):
        raise ValueError("Password must contain a number.")
    return _password_hasher.hash(password)


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        return _password_hasher.verify(encoded_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _jwt_secret(settings_object: Any = settings) -> str:
    secret = settings_object.JWT_SECRET_KEY
    if not isinstance(secret, str) or len(secret) < 32:
        raise AuthenticationConfigurationError(
            "JWT_SECRET_KEY must be configured with at least 32 characters."
        )
    return secret


def create_access_token(
    user_id: uuid.UUID,
    *,
    settings_object: Any = settings,
    now: datetime | None = None,
    token_version: int = 0,
) -> str:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Token creation time must be timezone-aware.")
    if token_version < 0:
        raise ValueError("Token version cannot be negative.")
    expires = current + timedelta(
        minutes=int(settings_object.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload = {
        "sub": str(user_id),
        "ver": token_version,
        "iat": int(current.timestamp()),
        "exp": int(expires.timestamp()),
        "iss": "signal",
        "aud": "signal-api",
    }
    return jwt.encode(
        payload,
        _jwt_secret(settings_object),
        algorithm=settings_object.JWT_ALGORITHM,
    )


def decode_access_token_claims(
    token: str,
    *,
    settings_object: Any = settings,
) -> tuple[uuid.UUID, int]:
    try:
        payload = jwt.decode(
            token,
            _jwt_secret(settings_object),
            algorithms=[settings_object.JWT_ALGORITHM],
            issuer="signal",
            audience="signal-api",
            options={"require": ["sub", "iat", "exp"]},
        )
        token_version = payload.get("ver", 0)
        if not isinstance(token_version, int) or isinstance(token_version, bool) or token_version < 0:
            raise ValueError("Invalid token version.")
        return uuid.UUID(payload["sub"]), token_version
    except AuthenticationConfigurationError:
        raise
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as exc:
        raise ValueError("Invalid or expired access token.") from exc


def decode_access_token(
    token: str,
    *,
    settings_object: Any = settings,
    now: datetime | None = None,
) -> uuid.UUID:
    # Keep the established helper contract for callers that need only the subject.
    return decode_access_token_claims(token, settings_object=settings_object)[0]
