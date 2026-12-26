"""Bounded per-user recommendation fan-out worker."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal
from app.models.user import User
from app.services.recommendation_engine import generate_user_recommendations


logger = logging.getLogger(__name__)
MAX_CONCURRENT_RECOMMENDATION_USERS = 8


@dataclass(frozen=True)
class RecommendationWorkerSummary:
    users_found: int
    users_completed: int
    users_failed: int
    recommendations_written: int
    results: list[dict[str, Any]]


async def run_recommendations_for_active_users(
    *,
    session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
    max_concurrency: int = MAX_CONCURRENT_RECOMMENDATION_USERS,
) -> RecommendationWorkerSummary:
    """Fan out independent recommendation jobs with per-user failure isolation."""
    if max_concurrency < 1:
        raise ValueError("max_concurrency must be positive.")

    async with session_factory() as session:
        user_ids = list(
            await session.scalars(
                select(User.id)
                .where(User.is_active.is_(True))
                .order_by(User.created_at.asc())
            )
        )

    semaphore = asyncio.Semaphore(max_concurrency)

    async def run_one(user_id) -> dict[str, Any]:
        async with semaphore:
            try:
                async with session_factory() as session:
                    result = await generate_user_recommendations(session, user_id)
                return {"status": "COMPLETED", **asdict(result)}
            except Exception as exc:
                logger.exception(
                    "Recommendation generation failed for user %s.",
                    user_id,
                )
                return {
                    "status": "FAILED",
                    "user_id": str(user_id),
                    "error_type": type(exc).__name__,
                }

    results = await asyncio.gather(*(run_one(user_id) for user_id in user_ids))
    completed = [result for result in results if result["status"] == "COMPLETED"]
    failed = len(results) - len(completed)
    total_written = sum(
        int(result.get("recommendations_written", 0))
        for result in completed
    )
    return RecommendationWorkerSummary(
        users_found=len(user_ids),
        users_completed=len(completed),
        users_failed=failed,
        recommendations_written=total_written,
        results=results,
    )
