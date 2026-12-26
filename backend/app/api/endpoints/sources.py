"""Read-only source health endpoint for the dashboard."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.source import Source
from app.schemas.source import SourceHealthResponse


router = APIRouter()


@router.get("/health", response_model=list[SourceHealthResponse])
async def list_source_health(
    db: AsyncSession = Depends(get_db),
):
    result = await db.scalars(
        select(Source).order_by(Source.type.asc(), Source.name.asc())
    )
    return [
        SourceHealthResponse(
            name=source.name,
            type=source.type,
            is_active=source.is_active,
            health_status=source.health_status,
            last_run_at=source.last_run_at,
        )
        for source in result
    ]
