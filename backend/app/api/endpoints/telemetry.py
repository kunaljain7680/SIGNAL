"""Authenticated user feedback and append-only telemetry endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.models.recommendation import Recommendation
from app.models.recommendation_feedback import RecommendationFeedback
from app.models.telemetry_event import TelemetryEvent
from app.models.technology import Technology
from app.models.user import User
from app.models.user_skill import UserSkill
from app.workers.recommendation_job_runner import enqueue_recommendation_job, run_recommendation_job
from app.schemas.telemetry import (
    RecommendationFeedbackCreateRequest,
    RecommendationFeedbackResponse,
    TelemetryCreateRequest,
    TelemetryResponse,
)


router = APIRouter()


@router.post("/telemetry", response_model=TelemetryResponse, status_code=201)
async def record_telemetry(
    request: TelemetryCreateRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    technology = await db.scalar(
        select(Technology).where(
            Technology.id == request.technology_id,
            Technology.status == "active",
        )
    )
    if technology is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active technology was not found.",
        )

    event = TelemetryEvent(
        user_id=user.id,
        technology_id=technology.id,
        event_type=request.event_type,
        metadata_json=request.metadata,
    )
    db.add(event)

    # Learning intent immediately informs future recommendations; affinity is
    # still recalculated in the separate batch, never on this request path.
    recommendation_date = None
    should_run_recommendations = False
    if request.event_type in {"marked_learning", "completed_learning"}:
        skill_status = (
            "pending" if request.event_type == "marked_learning" else "current"
        )
        completed_at = (
            datetime.now(timezone.utc)
            if request.event_type == "completed_learning"
            else None
        )
        statement = insert(UserSkill).values(
            user_id=user.id,
            technology_id=technology.id,
            status=skill_status,
            completed_at=completed_at,
        )
        statement = statement.on_conflict_do_update(
            index_elements=["user_id", "technology_id"],
            set_={
                "status": skill_status,
                "completed_at": completed_at,
            },
        )
        await db.execute(statement)
        recommendation_date, should_run_recommendations = await enqueue_recommendation_job(db, user.id)

    await db.commit()
    if should_run_recommendations and recommendation_date is not None:
        background_tasks.add_task(run_recommendation_job, user.id, recommendation_date=recommendation_date)
    await db.refresh(event)
    return TelemetryResponse(
        id=event.id,
        technology_id=event.technology_id,
        event_type=event.event_type,
        occurred_at=event.occurred_at,
    )


@router.post("/feedback", response_model=RecommendationFeedbackResponse, status_code=201)
async def submit_recommendation_feedback(
    request: RecommendationFeedbackCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    recommendation = await db.scalar(
        select(Recommendation).where(
            Recommendation.id == request.recommendation_id,
            Recommendation.user_id == user.id,
        )
    )
    if recommendation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recommendation was not found in this user account.",
        )

    event = TelemetryEvent(
        user_id=user.id,
        technology_id=recommendation.technology_id,
        event_type="explicit_rating",
        rating=request.rating,
        metadata_json={"recommendation_id": str(recommendation.id)},
    )
    db.add(event)
    await db.flush()

    feedback = RecommendationFeedback(
        user_id=user.id,
        recommendation_id=recommendation.id,
        technology_id=recommendation.technology_id,
        telemetry_event_id=event.id,
        rating=request.rating,
        comment=request.comment,
    )
    db.add(feedback)
    await db.commit()
    await db.refresh(feedback)
    return RecommendationFeedbackResponse(
        id=feedback.id,
        recommendation_id=feedback.recommendation_id,
        technology_id=feedback.technology_id,
        rating=feedback.rating,
        comment=feedback.comment,
        created_at=feedback.created_at,
    )
