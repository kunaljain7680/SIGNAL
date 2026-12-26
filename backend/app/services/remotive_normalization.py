"""Normalize Remotive job postings into one traceable event per raw job."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.normalized_event import NormalizedEvent
from app.models.source import Source
from app.models.source_event import SourceEvent
from app.models.source_event_scope import SourceEventScope


NORMALIZATION_INSERT_BATCH_SIZE = 500
REMOTIVE_SCOPE_KEY = "feed"


def _parse_publication_date(value: Any, fallback: datetime) -> datetime:
    if not isinstance(value, str) or not value.strip():
        return fallback
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return fallback
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_remotive_event(
    source_event: SourceEvent,
) -> NormalizedEvent | None:
    """Parse a Remotive job without copying its description into public evidence."""
    raw = source_event.raw_payload
    if not isinstance(raw, dict):
        return None

    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        return None

    tags = raw.get("tags")
    technology_mention = None
    if isinstance(tags, list):
        # A normalized event represents one technology. Preserve the provider's
        # tag order and use the first non-empty tag as the primary mention.
        for tag in tags:
            if isinstance(tag, str) and tag.strip():
                technology_mention = tag.strip()
                break
    if technology_mention is None:
        technology_mention = title.strip()

    company = raw.get("company_name")
    summary = title.strip()
    if isinstance(company, str) and company.strip():
        summary = f"{summary} at {company.strip()}"

    source_url = raw.get("url")
    if not isinstance(source_url, str) or not source_url.strip():
        source_url = None

    fetched_at = source_event.fetched_at
    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)

    return NormalizedEvent(
        source_event_id=source_event.id,
        technology_mention_text=technology_mention,
        resolved_technology_id=None,
        resolution_confidence=None,
        resolution_method=None,
        event_type="job_posting",
        occurred_at=_parse_publication_date(
            raw.get("publication_date"),
            fetched_at,
        ),
        summary_text=summary,
        source_url=source_url,
    )


def _record(normalized_event: NormalizedEvent) -> dict[str, Any]:
    return {
        "source_event_id": normalized_event.source_event_id,
        "technology_mention_text": normalized_event.technology_mention_text,
        "resolved_technology_id": normalized_event.resolved_technology_id,
        "resolution_confidence": normalized_event.resolution_confidence,
        "resolution_method": normalized_event.resolution_method,
        "event_type": normalized_event.event_type,
        "occurred_at": normalized_event.occurred_at,
        "summary_text": normalized_event.summary_text,
        "source_url": normalized_event.source_url,
    }


async def normalize_remotive_events(db: AsyncSession) -> int:
    """Normalize pending jobs feed records; raw payloads remain unchanged."""
    statement = (
        select(SourceEvent)
        .join(Source, SourceEvent.source_id == Source.id)
        .join(
            SourceEventScope,
            SourceEventScope.source_event_id == SourceEvent.id,
        )
        .outerjoin(
            NormalizedEvent,
            NormalizedEvent.source_event_id == SourceEvent.id,
        )
        .where(
            Source.type == "jobs",
            SourceEventScope.scope_key == REMOTIVE_SCOPE_KEY,
            NormalizedEvent.id.is_(None),
        )
        .order_by(SourceEvent.fetched_at.asc(), SourceEvent.id.asc())
    )
    result = await db.execute(statement)
    source_events = result.scalars().all()

    records = []
    seen_source_event_ids: set[uuid.UUID] = set()
    for source_event in source_events:
        if source_event.id in seen_source_event_ids:
            continue
        seen_source_event_ids.add(source_event.id)
        normalized_event = normalize_remotive_event(source_event)
        if normalized_event is not None:
            records.append(_record(normalized_event))

    inserted_count = 0
    for start in range(0, len(records), NORMALIZATION_INSERT_BATCH_SIZE):
        statement = insert(NormalizedEvent).values(
            records[start : start + NORMALIZATION_INSERT_BATCH_SIZE]
        )
        statement = statement.on_conflict_do_nothing(
            index_elements=["source_event_id"]
        )
        result = await db.execute(statement)
        inserted_count += max(0, int(result.rowcount or 0))

    if inserted_count:
        await db.commit()
    return inserted_count
