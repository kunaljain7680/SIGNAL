"""Read-only APIs for saved recommendations and category-change history."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.models.recommendation import Recommendation
from app.models.recommendation_history import RecommendationHistory
from app.models.technology import Technology
from app.models.user import User
from app.schemas.recommendation import (
    RecommendationHistoryResponse,
    RecommendationResponse,
)


router = APIRouter()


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
        )
        for rec, technology in result.all()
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
