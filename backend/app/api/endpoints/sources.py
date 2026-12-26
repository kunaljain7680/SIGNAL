"""Read-only source health endpoint for the dashboard."""

from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.source import Source
from app.models.ingestion_run import IngestionRun
from app.schemas.source import SourceHealthResponse


router = APIRouter()


@router.get("/health", response_model=list[SourceHealthResponse])
async def list_source_health(
    db: AsyncSession = Depends(get_db),
):
    latest_success = (
        select(
            IngestionRun.source_id.label("source_id"),
            func.max(IngestionRun.completed_at).label("last_successful_run_at"),
        )
        .where(
            IngestionRun.status == "COMPLETED",
            IngestionRun.completed_at.is_not(None),
        )
        .group_by(IngestionRun.source_id)
        .subquery()
    )
    result = await db.execute(
        select(Source, latest_success.c.last_successful_run_at)
        .outerjoin(latest_success, latest_success.c.source_id == Source.id)
        .order_by(Source.type.asc(), Source.name.asc())
    )
    responses = []
    for source, last_successful_run_at in result.all():
        config = source.config if isinstance(source.config, dict) else {}
        interval = config.get("schedule_interval_s")
        next_run_at = None
        if (
            source.last_run_at is not None
            and isinstance(interval, int)
            and not isinstance(interval, bool)
            and interval > 0
        ):
            next_run_at = source.last_run_at + timedelta(seconds=interval)
        responses.append(
            SourceHealthResponse(
                name=source.name,
                type=source.type,
                is_active=source.is_active,
                health_status=source.health_status,
                last_run_at=source.last_run_at,
                last_successful_run_at=last_successful_run_at,
                next_run_at=next_run_at,
            )
        )
    return responses
