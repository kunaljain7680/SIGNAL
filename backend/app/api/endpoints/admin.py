"""Protected operational visibility and dead-letter recovery endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.admin import require_admin_token
from app.core.database import get_db
from app.ingestion.registry import CONNECTOR_SOURCE_IDENTITY
from app.models.ingestion_failure import IngestionFailure
from app.models.ingestion_run import IngestionRun
from app.models.recommendation_job import RecommendationJob
from app.models.source import Source
from app.schemas.admin import (
    IngestionFailureAdminResponse,
    IngestionRunAdminResponse,
    RecommendationJobAdminResponse,
)
from app.workers.run_once import run_source_once
from app.workers.recommendation_job_runner import run_recommendation_job


router = APIRouter(dependencies=[Depends(require_admin_token)])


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
