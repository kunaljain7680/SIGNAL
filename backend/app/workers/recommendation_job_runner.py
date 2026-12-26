"""Idempotent per-user recommendation job state machine."""

from __future__ import annotations

import uuid
import logging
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
from app.models.user_domain_affinity import UserDomainAffinity
from app.services.recommendation_explanations import enrich_recommendation_explanations
from app.services.recommendation_engine import (
    RecommendationRunSummary,
    generate_user_recommendations,
)


logger = logging.getLogger(__name__)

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
    explanations_written: int = 0
    explanation_fallbacks: int = 0


def recommendation_job_idempotency_key(
    user_id: uuid.UUID,
    recommendation_date: date,
) -> str:
    return f"rec_{user_id}_{recommendation_date.isoformat()}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def requeue_recommendation_job_after_profile_change(
    job: RecommendationJob,
    *,
    now: datetime,
) -> bool:
    """Reset today's job after profile/skill inputs change, unless it is active."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Recommendation requeue clock must be timezone-aware.")
    current_time = now.astimezone(timezone.utc)
    started_at = job.started_at
    if started_at is not None:
        if started_at.tzinfo is None or started_at.utcoffset() is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        else:
            started_at = started_at.astimezone(timezone.utc)
    if (
        job.status == "RUNNING"
        and started_at is not None
        and started_at > current_time - timedelta(minutes=STALE_RUNNING_JOB_MINUTES)
    ):
        payload = dict(job.reasoning_payload or {})
        payload["rerun_requested"] = True
        job.reasoning_payload = payload
        job.updated_at = current_time
        return False
    job.status = "PENDING"
    job.current_step = "INIT"
    job.retry_count = 0
    job.next_retry_at = None
    job.reasoning_payload = {}
    job.error_message = None
    job.started_at = None
    job.completed_at = None
    job.updated_at = current_time
    return True


async def enqueue_recommendation_job(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> tuple[date, bool]:
    """Persist/requeue today's recommendation work in the caller's transaction."""
    current_time = now or _utcnow()
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("Recommendation enqueue clock must be timezone-aware.")
    current_time = current_time.astimezone(timezone.utc)
    run_date = current_time.date()
    idempotency_key = recommendation_job_idempotency_key(user_id, run_date)
    statement = insert(RecommendationJob).values(
        user_id=user_id,
        recommendation_date=run_date,
        idempotency_key=idempotency_key,
        status="PENDING",
        current_step="INIT",
        created_at=current_time,
        updated_at=current_time,
    ).on_conflict_do_nothing(index_elements=["idempotency_key"])
    await db.execute(statement)
    job = await db.scalar(
        select(RecommendationJob)
        .where(RecommendationJob.idempotency_key == idempotency_key)
        .with_for_update()
    )
    if job is None:
        raise LookupError("Recommendation job could not be enqueued or loaded.")
    return run_date, requeue_recommendation_job_after_profile_change(
        job,
        now=current_time,
    )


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
    """Run or resume one daily user job with persisted idempotency and retry state."""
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
            if job.status in {"DEAD_LETTER", "FAILED"}:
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
                return RecommendationJobResult(user_id, run_date, "RUNNING")

            job.status = "RUNNING"
            job.current_step = "RANK"
            job.started_at = now
            job.completed_at = None
            job.next_retry_at = None
            job.error_message = None
            job.updated_at = now

    # Ranking is deterministic and writes the numeric result before optional
    # explanation text is attempted. Its failure follows the job retry state.
    try:
        async with session_factory() as session:
            affinity_rows = await session.execute(
                select(
                    UserDomainAffinity.domain_tag,
                    UserDomainAffinity.affinity_score,
                ).where(UserDomainAffinity.user_id == user_id)
            )
            affinity_by_domain = {
                domain: float(score)
                for domain, score in affinity_rows.all()
            }
            generated: RecommendationRunSummary = await generate_user_recommendations(
                session,
                user_id,
                recommendation_date=run_date,
                affinity_by_domain=affinity_by_domain,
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

    # Explanations never change the score or category. Any provider/configuration
    # problem leaves the deterministic template and still permits job completion.
    explanation_summary = None
    explanation_payload: dict[str, Any] = {
        "status": "SKIPPED",
        "fallback": "deterministic_template",
    }
    try:
        async with session_factory() as session:
            async with session.begin():
                job = await session.scalar(
                    select(RecommendationJob)
                    .where(RecommendationJob.idempotency_key == idempotency_key)
                    .with_for_update()
                )
                if job is None:
                    raise LookupError("Recommendation job disappeared before reasoning.")
                job.current_step = "REASONING"
                job.updated_at = now_factory().astimezone(timezone.utc)

        async with session_factory() as session:
            job_id = await session.scalar(
                select(RecommendationJob.id).where(
                    RecommendationJob.idempotency_key == idempotency_key
                )
            )
            explanation_summary = await enrich_recommendation_explanations(
                session,
                user_id,
                run_date,
                recommendation_job_id=job_id,
            )
        explanation_payload = {
            "status": "COMPLETED",
            "recommendations_examined": explanation_summary.recommendations_examined,
            "explanations_written": explanation_summary.explanations_written,
            "template_fallbacks": explanation_summary.template_fallbacks,
            "skipped_no_provider": explanation_summary.skipped_no_provider,
            "provider_failures": explanation_summary.provider_failures,
        }
    except Exception:
        logger.exception(
            "Recommendation explanation stage failed for user %s; "
            "numeric recommendations remain saved and template text is retained.",
            user_id,
        )
        explanation_payload = {
            "status": "FAILED",
            "fallback": "deterministic_template",
        }

    async with session_factory() as session:
        async with session.begin():
            job = await session.scalar(
                select(RecommendationJob)
                .where(RecommendationJob.idempotency_key == idempotency_key)
                .with_for_update()
            )
            if job is None:
                raise LookupError("Recommendation job disappeared before publishing.")
            job.current_step = "PUBLISHING"
            rerun_requested = bool((job.reasoning_payload or {}).get("rerun_requested"))
            job.reasoning_payload = {
                **explanation_payload,
                "rerun_requested": rerun_requested,
            }
            job.updated_at = now_factory().astimezone(timezone.utc)

    completed_at = now_factory()
    if completed_at.tzinfo is None or completed_at.utcoffset() is None:
        completed_at = now
    completed_at = completed_at.astimezone(timezone.utc)
    rerun_requested = False
    async with session_factory() as session:
        async with session.begin():
            job = await session.scalar(
                select(RecommendationJob)
                .where(RecommendationJob.idempotency_key == idempotency_key)
                .with_for_update()
            )
            if job is None:
                raise LookupError("Recommendation job disappeared before completion.")
            rerun_requested = bool((job.reasoning_payload or {}).get("rerun_requested"))
            if rerun_requested:
                job.status = "PENDING"
                job.current_step = "INIT"
                job.retry_count = 0
                job.started_at = None
                job.completed_at = None
                job.next_retry_at = None
                job.reasoning_payload = {}
                job.error_message = None
                job.updated_at = completed_at
            else:
                job.status = "COMPLETED"
                job.current_step = "DONE"
                job.completed_at = completed_at
                job.next_retry_at = None
                job.error_message = None
                job.updated_at = completed_at

    if rerun_requested:
        return await run_recommendation_job(
            user_id,
            recommendation_date=run_date,
            session_factory=session_factory,
            now_factory=now_factory,
        )

    return RecommendationJobResult(
        user_id=user_id,
        recommendation_date=run_date,
        status="COMPLETED",
        recommendations_written=generated.recommendations_written,
        category_counts=generated.category_counts,
        explanations_written=(
            explanation_summary.explanations_written
            if explanation_summary is not None
            else 0
        ),
        explanation_fallbacks=(
            explanation_summary.template_fallbacks
            if explanation_summary is not None
            else generated.recommendations_written
        ),
    )
