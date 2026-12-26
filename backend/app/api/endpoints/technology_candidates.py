"""Protected read/review API for technology candidates."""

from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.technology_candidate import TechnologyCandidate
from app.schemas.technology_candidate import (
    CandidateReviewRequest,
    TechnologyCandidateResponse,
)
from app.services.candidate_review import review_technology_candidate


router = APIRouter()


async def require_admin_token(
    supplied_token: str | None = Header(default=None, alias="X-SIGNAL-ADMIN-TOKEN"),
) -> None:
    configured_token = settings.SIGNAL_ADMIN_TOKEN
    if not configured_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Candidate review is disabled until SIGNAL_ADMIN_TOKEN is configured.",
        )
    if not supplied_token or not secrets.compare_digest(
        supplied_token,
        configured_token,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid SIGNAL admin token is required.",
        )


@router.get(
    "/",
    response_model=list[TechnologyCandidateResponse],
    dependencies=[Depends(require_admin_token)],
)
async def list_candidates(
    candidate_status: str = Query(default="pending", alias="status", pattern="^(pending|approved|rejected|merged)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    result = await db.scalars(
        select(TechnologyCandidate)
        .where(TechnologyCandidate.status == candidate_status)
        .order_by(TechnologyCandidate.updated_at.desc(), TechnologyCandidate.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result)


@router.post(
    "/{candidate_id}/review",
    response_model=TechnologyCandidateResponse,
    dependencies=[Depends(require_admin_token)],
)
async def review_candidate(
    candidate_id: uuid.UUID,
    request: CandidateReviewRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        await review_technology_candidate(
            db,
            candidate_id,
            action=request.action,
            technology_id=request.technology_id,
            canonical_name=request.canonical_name,
            slug=request.slug,
            description=request.description,
            domain_tags=request.domain_tags,
            learning_effort_hours_estimate=request.learning_effort_hours_estimate,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    candidate = await db.get(TechnologyCandidate, candidate_id)
    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Technology candidate was not found after review.",
        )
    return candidate
