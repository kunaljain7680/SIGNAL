"""Bounded per-user recommendation fan-out with stale-job recovery."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal
from app.models.recommendation_job import RecommendationJob
from app.models.user import User
from app.workers.recommendation_job_runner import run_recommendation_job


logger = logging.getLogger(__name__)
MAX_CONCURRENT_RECOMMENDATION_USERS = 8
STALE_RUNNING_JOB_MINUTES = 30
MAX_RECOVERY_JOBS_PER_CYCLE = 1_000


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
    now: datetime | None = None,
) -> RecommendationWorkerSummary:
    """Run today's jobs and resume due/stale jobs with per-user failure isolation."""
    if max_concurrency < 1:
        raise ValueError("max_concurrency must be positive.")
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("Recommendation worker clock must be timezone-aware.")
    current_time = current_time.astimezone(timezone.utc)
    today = current_time.date()
    stale_cutoff = current_time - timedelta(minutes=STALE_RUNNING_JOB_MINUTES)

    async with session_factory() as session:
        active_user_ids = list(
            await session.scalars(
                select(User.id)
                .where(User.is_active.is_(True))
                .order_by(User.created_at.asc())
            )
        )
        due_jobs_result = await session.execute(
            select(
                RecommendationJob.user_id,
                RecommendationJob.recommendation_date,
            )
            .join(User, User.id == RecommendationJob.user_id)
            .where(
                User.is_active.is_(True),
                or_(
                    RecommendationJob.status == "PENDING",
                    and_(
                        RecommendationJob.status == "RETRYING",
                        or_(
                            RecommendationJob.next_retry_at.is_(None),
                            RecommendationJob.next_retry_at <= current_time,
                        ),
                    ),
                    and_(
                        RecommendationJob.status == "RUNNING",
                        or_(
                            RecommendationJob.started_at.is_(None),
                            RecommendationJob.started_at < stale_cutoff,
                        ),
                    ),
                ),
            )
            .order_by(
                RecommendationJob.recommendation_date.asc(),
                RecommendationJob.created_at.asc(),
            )
            .limit(MAX_RECOVERY_JOBS_PER_CYCLE)
        )
        due_job_specs = set(due_jobs_result.all())

    # Include the current daily job for every active user and merge it with
    # retries/recovery candidates. Idempotency keys collapse duplicate triggers.
    job_specs = set(due_job_specs)
    job_specs.update((user_id, today) for user_id in active_user_ids)
    ordered_specs = sorted(job_specs, key=lambda row: (row[1], str(row[0])))

    semaphore = asyncio.Semaphore(max_concurrency)

    async def run_one(user_id, recommendation_date: date) -> dict[str, Any]:
        async with semaphore:
            try:
                result = await run_recommendation_job(
                    user_id,
                    recommendation_date=recommendation_date,
                    session_factory=session_factory,
                    now_factory=lambda: current_time,
                )
                return asdict(result)
            except Exception as exc:
                logger.exception(
                    "Recommendation job failed for user %s on %s.",
                    user_id,
                    recommendation_date,
                )
                return {
                    "status": "FAILED",
                    "user_id": str(user_id),
                    "recommendation_date": recommendation_date.isoformat(),
                    "error_type": type(exc).__name__,
                }

    results = await asyncio.gather(
        *(run_one(user_id, recommendation_date) for user_id, recommendation_date in ordered_specs)
    )
    completed = [result for result in results if result["status"] == "COMPLETED"]
    failed = [
        result for result in results
        if result["status"] in {"FAILED", "DEAD_LETTER"}
    ]
    total_written = sum(
        int(result.get("recommendations_written", 0))
        for result in completed
    )
    return RecommendationWorkerSummary(
        users_found=len(ordered_specs),
        users_completed=len(completed),
        users_failed=len(failed),
        recommendations_written=total_written,
        results=results,
    )
