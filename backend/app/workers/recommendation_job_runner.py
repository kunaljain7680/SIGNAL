"""Idempotent per-user recommendation job state machine."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal
from app.models.recommendation_job import RecommendationJob
from app.services.recommendation_engine import (
    RecommendationRunSummary,
    generate_user_recommendations,
)


RECOMMENDATION_RETRY_BACKOFF_SECONDS = (30, 120, 480)
STALE_RUNNING_JOB_MINUTES = 30


@dataclass(frozen=True)
class RecommendationJobResult:
    user_id: uuid.UUID
    recommendation_date: date
    status: str
    recommendations_written: int = 0
    category_counts: dict[str, int] | None = None
    error_type: str | None = None
    next_retry_at: datetime | None = None


def recommendation_job_idempotency_key(
    user_id: uuid.UUID,
    recommendation_date: date,
) -> str:
    return f"rec_{user_id}_{recommendation_date.isoformat()}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _is_transient_job_error(error: Exception) -> bool:
    current: BaseException | None = error
    visited: set[int] = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        if isinstance(
            current,
            (
                httpx.TimeoutException,
                httpx.NetworkError,
                httpx.RemoteProtocolError,
                OperationalError,
            ),
        ):
            return True
        if isinstance(current, httpx.HTTPStatusError):
            status_code = current.response.status_code
            return status_code == 429 or 500 <= status_code <= 599
        if isinstance(current, DBAPIError) and current.connection_invalidated:
            return True
        current = current.__cause__ or current.__context__
    return False


async def run_recommendation_job(
    user_id: uuid.UUID,
    *,
    recommendation_date: date | None = None,
    session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
    now_factory: Callable[[], datetime] = _utcnow,
) -> RecommendationJobResult:
    """Run or resume one daily user job; duplicate triggers share one idempotency key."""
    now = now_factory()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Recommendation job clock must be timezone-aware.")
    now = now.astimezone(timezone.utc)
    run_date = recommendation_date or now.date()
    idempotency_key = recommendation_job_idempotency_key(user_id, run_date)

    async with session_factory() as session:
        async with session.begin():
            statement = insert(RecommendationJob).values(
                user_id=user_id,
                recommendation_date=run_date,
                idempotency_key=idempotency_key,
                status="PENDING",
                current_step="INIT",
            )
            statement = statement.on_conflict_do_nothing(
                index_elements=["idempotency_key"]
            )
            await session.execute(statement)

            job = await session.scalar(
                select(RecommendationJob)
                .where(RecommendationJob.idempotency_key == idempotency_key)
                .with_for_update()
            )
            if job is None:
                raise LookupError("Recommendation job could not be created or loaded.")

            if job.status == "COMPLETED":
                return RecommendationJobResult(
                    user_id,
                    run_date,
                    "COMPLETED",
                    0,
                    {},
                )
            if job.status == "DEAD_LETTER" or job.status == "FAILED":
                return RecommendationJobResult(
                    user_id,
                    run_date,
                    job.status,
                    error_type="PreviousAttemptFailed",
                )
            if job.next_retry_at is not None and job.next_retry_at > now:
                return RecommendationJobResult(
                    user_id,
                    run_date,
                    "RETRYING",
                    next_retry_at=job.next_retry_at,
                )
            if (
                job.status == "RUNNING"
                and job.started_at is not None
                and job.started_at > now - timedelta(minutes=STALE_RUNNING_JOB_MINUTES)
            ):
                return RecommendationJobResult(
                    user_id,
                    run_date,
                    "RUNNING",
                )

            job.status = "RUNNING"
            job.current_step = "RANK"
            job.started_at = now
            job.completed_at = None
            job.next_retry_at = None
            job.error_message = None
            job.updated_at = now

    try:
        async with session_factory() as session:
            generated: RecommendationRunSummary = await generate_user_recommendations(
                session,
                user_id,
                recommendation_date=run_date,
            )
    except Exception as exc:
        failure_time = now_factory()
        if failure_time.tzinfo is None or failure_time.utcoffset() is None:
            failure_time = now
        failure_time = failure_time.astimezone(timezone.utc)

        async with session_factory() as session:
            async with session.begin():
                job = await session.scalar(
                    select(RecommendationJob)
                    .where(RecommendationJob.idempotency_key == idempotency_key)
                    .with_for_update()
                )
                if job is None:
                    raise LookupError("Recommendation job disappeared after failure.")

                job.retry_count += 1
                job.error_message = f"{type(exc).__name__}: {exc}"
                job.updated_at = failure_time

                if _is_transient_job_error(exc):
                    if job.retry_count <= len(RECOMMENDATION_RETRY_BACKOFF_SECONDS):
                        delay = RECOMMENDATION_RETRY_BACKOFF_SECONDS[job.retry_count - 1]
                        job.status = "RETRYING"
                        job.next_retry_at = failure_time + timedelta(seconds=delay)
                    else:
                        job.status = "DEAD_LETTER"
                        job.next_retry_at = None
                else:
                    job.status = "FAILED"
                    job.next_retry_at = None

                return RecommendationJobResult(
                    user_id,
                    run_date,
                    job.status,
                    error_type=type(exc).__name__,
                    next_retry_at=job.next_retry_at,
                )

    completed_at = now_factory()
    if completed_at.tzinfo is None or completed_at.utcoffset() is None:
        completed_at = now
    completed_at = completed_at.astimezone(timezone.utc)
    async with session_factory() as session:
        async with session.begin():
            job = await session.scalar(
                select(RecommendationJob)
                .where(RecommendationJob.idempotency_key == idempotency_key)
                .with_for_update()
            )
            if job is None:
                raise LookupError("Recommendation job disappeared before completion.")
            job.status = "COMPLETED"
            job.current_step = "DONE"
            job.completed_at = completed_at
            job.next_retry_at = None
            job.error_message = None
            job.updated_at = completed_at

    return RecommendationJobResult(
        user_id=user_id,
        recommendation_date=run_date,
        status="COMPLETED",
        recommendations_written=generated.recommendations_written,
        category_counts=generated.category_counts,
    )
