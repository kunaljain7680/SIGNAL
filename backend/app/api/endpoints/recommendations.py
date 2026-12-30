"""Read-only APIs for saved recommendations and category-change history."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.models.recommendation import Recommendation
from app.models.recommendation_job import RecommendationJob
from app.models.recommendation_history import RecommendationHistory
from app.models.signal_snapshot import SignalSnapshot
from app.models.technology import Technology
from app.models.user import User
from app.models.user_skill import UserSkill
from app.workers.recommendation_job_runner import enqueue_recommendation_job, run_recommendation_job
from app.schemas.recommendation import (
    RecommendationHistoryResponse,
    RecommendationResponse,
    RecommendationJobStatusResponse,
)


router = APIRouter()


def is_recommendation_stale(
    recommendation_snapshot_id,
    latest_snapshot: SignalSnapshot | None,
    *,
    now: datetime,
    max_age_days: int,
) -> bool:
    """Flag missing/outdated evidence or a recommendation built from an old snapshot."""
    if max_age_days < 1:
        raise ValueError("Recommendation staleness threshold must be at least one day.")
    if latest_snapshot is None:
        return True

    computed_at = latest_snapshot.computed_at
    if computed_at.tzinfo is None or computed_at.utcoffset() is None:
        computed_at = computed_at.replace(tzinfo=timezone.utc)
    current_time = now
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("Staleness comparison clock must be timezone-aware.")

    if computed_at < current_time.astimezone(timezone.utc) - timedelta(days=max_age_days):
        return True

    # A new snapshot exists, but this recommendation has not been reranked against it.
    return recommendation_snapshot_id != latest_snapshot.id



@router.post("/refresh", response_model=RecommendationJobStatusResponse, status_code=status.HTTP_202_ACCEPTED)
async def refresh_recommendations(
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Queue or requeue this user's durable daily recommendation job."""
    recommendation_date, should_run = await enqueue_recommendation_job(db, user.id)
    await db.commit()
    job = await db.scalar(
        select(RecommendationJob).where(
            RecommendationJob.user_id == user.id,
            RecommendationJob.recommendation_date == recommendation_date,
        )
    )
    if job is None:
        raise HTTPException(status_code=500, detail="Recommendation job could not be loaded after enqueue.")
    if should_run:
        background_tasks.add_task(
            run_recommendation_job,
            user.id,
            recommendation_date=recommendation_date,
        )
    return job


@router.get("/jobs/latest", response_model=RecommendationJobStatusResponse | None)
async def latest_recommendation_job(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Expose this user's latest durable recommendation-job state."""
    return await db.scalar(
        select(RecommendationJob)
        .where(RecommendationJob.user_id == user.id)
        .order_by(
            RecommendationJob.recommendation_date.desc(),
            RecommendationJob.created_at.desc(),
        )
        .limit(1)
    )

@router.get("/", response_model=list[RecommendationResponse])
async def list_recommendations(
    category: str | None = Query(
        default=None,
        pattern="^(LEARN_NOW|WATCH|LATER|HYPE_RISK)$",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    latest_date = await db.scalar(
        select(func.max(Recommendation.recommendation_date)).where(
            Recommendation.user_id == user.id
        )
    )
    if latest_date is None:
        return []

    statement = (
        select(Recommendation, Technology)
        .join(Technology, Recommendation.technology_id == Technology.id)
        .where(
            Recommendation.user_id == user.id,
            Recommendation.recommendation_date == latest_date,
            # Current and pending skills are not things the user should be
            # told to learn again, even if an older recommendation row remains.
            Recommendation.technology_id.not_in(
                select(UserSkill.technology_id).where(UserSkill.user_id == user.id)
            ),
        )
    )
    if category is not None:
        statement = statement.where(Recommendation.category == category)
    statement = (
        statement.order_by(
            Recommendation.category.asc(),
            Recommendation.signal_score.desc(),
            Recommendation.relevance_score.desc(),
            Technology.canonical_name.asc(),
        )
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(statement)
    rows = result.all()
    if not rows:
        return []

    technology_ids = {technology.id for _, technology in rows}
    snapshot_result = await db.execute(
        select(SignalSnapshot)
        .where(
            SignalSnapshot.technology_id.in_(technology_ids),
            SignalSnapshot.formula_version == "signal_v1",
        )
        .order_by(
            SignalSnapshot.technology_id.asc(),
            SignalSnapshot.window_end.desc(),
            SignalSnapshot.computed_at.desc(),
        )
    )
    latest_snapshot_by_technology: dict = {}
    for snapshot in snapshot_result.scalars().all():
        latest_snapshot_by_technology.setdefault(snapshot.technology_id, snapshot)

    now = datetime.now(timezone.utc)
    return [
        RecommendationResponse(
            id=rec.id,
            technology_id=technology.id,
            canonical_name=technology.canonical_name,
            description=technology.description,
            domain_tags=technology.domain_tags,
            category=rec.category,
            signal_score=rec.signal_score,
            relevance_score=rec.relevance_score,
            confidence=rec.confidence,
            hype_score=rec.hype_score,
            reasoning_text=rec.reasoning_text,
            scoring_config_version=rec.scoring_config_version,
            recommendation_date=rec.recommendation_date,
            updated_at=rec.updated_at,
            stale=is_recommendation_stale(
                rec.signal_snapshot_id,
                latest_snapshot_by_technology.get(technology.id),
                now=now,
                max_age_days=settings.RECOMMENDATION_STALE_AFTER_DAYS,
            ),
        )
        for rec, technology in rows
    ]


@router.get("/history", response_model=list[RecommendationHistoryResponse])
async def list_recommendation_history(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(RecommendationHistory, Technology)
        .join(Technology, RecommendationHistory.technology_id == Technology.id)
        .where(RecommendationHistory.user_id == user.id)
        .order_by(
            RecommendationHistory.changed_at.desc(),
            RecommendationHistory.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    return [
        RecommendationHistoryResponse(
            technology_id=technology.id,
            canonical_name=technology.canonical_name,
            previous_category=history.previous_category,
            new_category=history.new_category,
            changed_at=history.changed_at,
        )
        for history, technology in result.all()
    ]
