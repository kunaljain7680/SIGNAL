"""Protected read/review API for technology candidates."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.admin import require_admin_token
from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.models.technology_candidate import TechnologyCandidate
from app.models.user import User
from app.schemas.technology_candidate import (
    CandidateReviewRequest,
    TechnologyCandidateResponse,
    TechnologyRequestCreate,
)
from app.services.candidate_review import review_technology_candidate
from app.services.candidate_classification import create_user_technology_candidate


router = APIRouter()




@router.post(
    "/request",
    response_model=TechnologyCandidateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_technology(
    request: TechnologyRequestCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Classify a missing user-requested technology and submit it for review."""
    try:
        summary = await create_user_technology_candidate(
            db,
            request.mention_text,
            request.context,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    if not summary.ai_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Technology classification is unavailable because no AI provider "
                "is configured. The request was not saved."
            ),
        )
    if not summary.classification_succeeded or summary.candidate is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "SIGNAL could not confidently classify this request. "
                "No catalogue entry was created; please try again later."
            ),
        )
    return summary.candidate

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
