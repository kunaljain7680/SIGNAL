"""Admin-token dependency for operational and taxonomy-review endpoints."""

import secrets

from fastapi import Depends, Header, HTTPException, status

from app.core.config import settings


async def require_admin_token(
    supplied_token: str | None = Header(default=None, alias="X-SIGNAL-ADMIN-TOKEN"),
) -> None:
    configured_token = settings.SIGNAL_ADMIN_TOKEN
    if not configured_token or len(configured_token) < 24:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin actions are disabled until SIGNAL_ADMIN_TOKEN is configured.",
        )
    if not supplied_token or not secrets.compare_digest(
        supplied_token,
        configured_token,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid SIGNAL admin token is required.",
        )
