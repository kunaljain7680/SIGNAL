"""Protected operational visibility and dead-letter recovery endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.admin import require_admin_token
from app.core.database import get_db
from app.ingestion.registry import CONNECTOR_SOURCE_IDENTITY
from app.models.ingestion_failure import IngestionFailure
from app.models.ingestion_run import IngestionRun
from app.models.recommendation_job import RecommendationJob
from app.models.recommendation_history import RecommendationHistory
from app.models.llm_usage import LLMUsage
from app.models.normalized_event import NormalizedEvent
from app.models.signal_snapshot import SignalSnapshot
from app.models.source_event import SourceEvent
from app.models.source import Source
from app.schemas.admin import (
    IngestionFailureAdminResponse,
    IngestionRunAdminResponse,
    RecommendationJobAdminResponse,
)
from app.workers.run_once import run_source_once
from app.workers.recommendation_job_runner import run_recommendation_job


router = APIRouter(dependencies=[Depends(require_admin_token)])



@router.get("/metrics")
async def get_operational_metrics(
    db: AsyncSession = Depends(get_db),
):
    """Return a read-only 24-hour operations summary."""
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=24)

    source_result = await db.scalars(
        select(Source).order_by(Source.type.asc(), Source.name.asc())
    )
    source_rows = source_result.all()

    event_result = await db.execute(
        select(SourceEvent.source_id, func.count(SourceEvent.id))
        .where(SourceEvent.fetched_at >= since)
        .group_by(SourceEvent.source_id)
    )
    events_by_source = {
        source_id: int(count) for source_id, count in event_result.all()
    }

    run_result = await db.execute(
        select(
            IngestionRun.source_id,
            func.count(IngestionRun.id),
            func.sum(
                case(
                    (IngestionRun.status.in_(("FAILED", "DEAD_LETTER")), 1),
                    else_=0,
                )
            ),
            func.coalesce(func.sum(IngestionRun.retry_count), 0),
            func.avg(
                extract("epoch", IngestionRun.completed_at - IngestionRun.started_at)
            ),
        )
        .where(IngestionRun.started_at >= since)
        .group_by(IngestionRun.source_id)
    )
    runs_by_source = {
        source_id: {
            "runs_24h": int(run_count or 0),
            "failed_runs_24h": int(failed_count or 0),
            "retries_24h": int(retry_count or 0),
            "average_run_seconds_24h": (
                round(float(avg_seconds), 3)
                if avg_seconds is not None
                else None
            ),
        }
        for source_id, run_count, failed_count, retry_count, avg_seconds in run_result.all()
    }

    resolution_result = await db.execute(
        select(NormalizedEvent.resolution_method, func.count(NormalizedEvent.id))
        .where(NormalizedEvent.normalized_at >= since)
        .group_by(NormalizedEvent.resolution_method)
    )
    resolution_methods = {
        (method or "unresolved"): int(count)
        for method, count in resolution_result.all()
    }

    llm_result = await db.execute(
        select(
            func.count(LLMUsage.id),
            func.coalesce(func.sum(case((LLMUsage.success.is_(False), 1), else_=0)), 0),
            func.coalesce(func.sum(LLMUsage.input_tokens), 0),
            func.coalesce(func.sum(LLMUsage.output_tokens), 0),
            func.coalesce(func.sum(LLMUsage.estimated_cost_usd), 0.0),
            func.avg(LLMUsage.latency_ms),
        ).where(LLMUsage.created_at >= since)
    )
    (
        llm_attempts,
        llm_failures,
        input_tokens,
        output_tokens,
        estimated_cost,
        average_latency,
    ) = llm_result.one()

    source_metrics = []
    for source in source_rows:
        run_metrics = runs_by_source.get(source.id, {})
        run_count = run_metrics.get("runs_24h", 0)
        failed_count = run_metrics.get("failed_runs_24h", 0)
        last_run_at = source.last_run_at
        if last_run_at is not None and (
            last_run_at.tzinfo is None or last_run_at.utcoffset() is None
        ):
            last_run_at = last_run_at.replace(tzinfo=timezone.utc)

        source_metrics.append(
            {
                "name": source.name,
                "type": source.type,
                "active": source.is_active,
                "health_status": source.health_status,
                "last_run_at": source.last_run_at,
                "freshness_seconds": (
                    max(
                        0,
                        int((now - last_run_at.astimezone(timezone.utc)).total_seconds()),
                    )
                    if last_run_at is not None
                    else None
                ),
                "events_24h": events_by_source.get(source.id, 0),
                "runs_24h": run_count,
                "failed_runs_24h": failed_count,
                "failure_rate_24h": (
                    round(failed_count / run_count, 4) if run_count else None
                ),
                "retries_24h": run_metrics.get("retries_24h", 0),
                "average_run_seconds_24h": run_metrics.get(
                    "average_run_seconds_24h"
                ),
            }
        )

    pending_ingestion = await db.scalar(
        select(func.count()).select_from(IngestionRun).where(
            IngestionRun.status.in_(("PENDING", "FETCHING", "NORMALIZING", "RETRYING"))
        )
    )
    pending_recommendations = await db.scalar(
        select(func.count()).select_from(RecommendationJob).where(
            RecommendationJob.status.in_(
                ("PENDING", "RUNNING", "RETRYING", "REASONING_DONE", "PUBLISHING")
            )
        )
    )
    ingestion_run_dead_letters = await db.scalar(
        select(func.count()).select_from(IngestionRun).where(
            IngestionRun.status == "DEAD_LETTER"
        )
    )
    ingestion_failure_dead_letters = await db.scalar(
        select(func.count()).select_from(IngestionFailure).where(
            IngestionFailure.status == "DEAD_LETTER"
        )
    )
    recommendation_dead_letters = await db.scalar(
        select(func.count()).select_from(RecommendationJob).where(
            RecommendationJob.status == "DEAD_LETTER"
        )
    )
    signal_snapshots_24h = await db.scalar(
        select(func.count()).select_from(SignalSnapshot).where(
            SignalSnapshot.computed_at >= since
        )
    )
    recommendation_changes_24h = await db.scalar(
        select(func.count()).select_from(RecommendationHistory).where(
            RecommendationHistory.changed_at >= since
        )
    )

    return {
        "generated_at": now,
        "window_hours": 24,
        "sources": source_metrics,
        "pipeline": {
            "pending_ingestion_runs": int(pending_ingestion or 0),
            "pending_recommendation_jobs": int(pending_recommendations or 0),
            "ingestion_run_dead_letters": int(ingestion_run_dead_letters or 0),
            "ingestion_failure_dead_letters": int(
                ingestion_failure_dead_letters or 0
            ),
            "recommendation_dead_letters": int(recommendation_dead_letters or 0),
        },
        "ai": {
            "attempts_24h": int(llm_attempts or 0),
            "failures_24h": int(llm_failures or 0),
            "input_tokens_24h": int(input_tokens or 0),
            "output_tokens_24h": int(output_tokens or 0),
            "estimated_cost_usd_24h": round(float(estimated_cost or 0.0), 6),
            "average_latency_ms_24h": (
                round(float(average_latency), 2)
                if average_latency is not None
                else None
            ),
        },
        "analysis": {
            "resolution_methods_24h": resolution_methods,
            "signal_snapshots_24h": int(signal_snapshots_24h or 0),
            "recommendation_category_changes_24h": int(
                recommendation_changes_24h or 0
            ),
        },
    }


@router.get("/ingestion-runs", response_model=list[IngestionRunAdminResponse])
async def list_ingestion_runs(
    run_status: str | None = Query(
        default=None,
        alias="status",
        pattern="^(PENDING|FETCHING|NORMALIZING|COMPLETED|FAILED|RETRYING|DEAD_LETTER)$",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    statement = select(IngestionRun).order_by(
        IngestionRun.started_at.desc(),
        IngestionRun.id.desc(),
    )
    if run_status is not None:
        statement = statement.where(IngestionRun.status == run_status)
    result = await db.scalars(statement.limit(limit).offset(offset))
    return list(result)


@router.post(
    "/ingestion-runs/{run_id}/recover",
    response_model=IngestionRunAdminResponse,
)
async def recover_ingestion_run(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    old_run = await db.scalar(
        select(IngestionRun)
        .where(IngestionRun.id == run_id)
        .with_for_update()
    )
    if old_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ingestion run was not found.",
        )
    if old_run.status not in {"FAILED", "DEAD_LETTER"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only failed or dead-letter ingestion runs can be recovered.",
        )

    source = await db.get(Source, old_run.source_id)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The source for this ingestion run no longer exists.",
        )
    connector_name = next(
        (
            name
            for name, identity in CONNECTOR_SOURCE_IDENTITY.items()
            if identity == (source.name, source.type)
        ),
        None,
    )
    if connector_name is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No connector is registered for this source.",
        )

    # The original failed attempt remains in history. Recovery creates a fresh
    # run through the normal minimum-interval and provider-preflight safeguards.
    await db.commit()
    outcome = await run_source_once(connector_name, recovery_attempt=True)
    if outcome.status == "SKIPPED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=outcome.error_message or "The source is not yet eligible for a retry.",
        )
    if outcome.run_id is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Recovery did not create a new ingestion run.",
        )
    recovered_run = await db.get(IngestionRun, outcome.run_id)
    return recovered_run


@router.get("/ingestion-failures", response_model=list[IngestionFailureAdminResponse])
async def list_ingestion_failures(
    failure_status: str | None = Query(
        default=None,
        alias="status",
        pattern="^(PENDING|RETRYING|RESOLVED|DEAD_LETTER)$",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    statement = select(IngestionFailure).order_by(
        IngestionFailure.created_at.desc(),
        IngestionFailure.id.desc(),
    )
    if failure_status is not None:
        statement = statement.where(IngestionFailure.status == failure_status)
    result = await db.scalars(statement.limit(limit).offset(offset))
    return list(result)


@router.post("/ingestion-failures/{failure_id}/resolve", status_code=204)
async def resolve_ingestion_failure(
    failure_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    failure = await db.scalar(
        select(IngestionFailure)
        .where(IngestionFailure.id == failure_id)
        .with_for_update()
    )
    if failure is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ingestion failure was not found.",
        )
    if failure.status == "RESOLVED":
        return None
    failure.status = "RESOLVED"
    failure.resolved_at = datetime.now(timezone.utc)
    failure.next_retry_at = None
    await db.commit()
    return None


@router.get("/recommendation-jobs", response_model=list[RecommendationJobAdminResponse])
async def list_recommendation_jobs(
    job_status: str | None = Query(
        default=None,
        alias="status",
        pattern="^(PENDING|RUNNING|RETRYING|REASONING_DONE|PUBLISHING|COMPLETED|FAILED|DEAD_LETTER)$",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    statement = select(RecommendationJob).order_by(
        RecommendationJob.updated_at.desc(),
        RecommendationJob.id.desc(),
    )
    if job_status is not None:
        statement = statement.where(RecommendationJob.status == job_status)
    result = await db.scalars(statement.limit(limit).offset(offset))
    return list(result)


@router.post(
    "/recommendation-jobs/{job_id}/recover",
    response_model=RecommendationJobAdminResponse,
)
async def recover_recommendation_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    job = await db.scalar(
        select(RecommendationJob)
        .where(RecommendationJob.id == job_id)
        .with_for_update()
    )
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recommendation job was not found.",
        )
    if job.status not in {"FAILED", "DEAD_LETTER"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only failed or dead-letter recommendation jobs can be recovered.",
        )
    user_id = job.user_id
    run_date = job.recommendation_date
    job.status = "PENDING"
    job.current_step = "INIT"
    job.retry_count = 0
    job.next_retry_at = None
    job.error_message = None
    job.started_at = None
    job.completed_at = None
    job.updated_at = datetime.now(timezone.utc)
    await db.commit()

    await run_recommendation_job(user_id, recommendation_date=run_date)
    await db.refresh(job)
    return job
