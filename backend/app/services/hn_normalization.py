import uuid
from datetime import datetime

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.normalized_event import NormalizedEvent
from app.models.source import Source
from app.models.source_event import SourceEvent
from app.models.source_event_scope import SourceEventScope
from app.models.technology import Technology


# Six columns are written for each normalized event. Keep batches well below
# PostgreSQL's 65,535 bind-parameter limit.
NORMALIZATION_INSERT_BATCH_SIZE = 1_000


def normalize_hn_event(
    source_event: SourceEvent,
    technology_id: uuid.UUID,
    technology_mention_text: str,
) -> NormalizedEvent | None:
    """Parse one HN raw event while retaining its deterministic scope identity."""
    raw = source_event.raw_payload
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        return None

    created_at_str = raw.get("created_at")
    if not isinstance(created_at_str, str) or not created_at_str.strip():
        return None
    if created_at_str.endswith("Z"):
        created_at_str = f"{created_at_str[:-1]}+00:00"

    try:
        occurred_at = datetime.fromisoformat(created_at_str)
    except ValueError:
        return None
    if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
        return None

    source_url = raw.get("url")
    if not isinstance(source_url, str) or not source_url.strip():
        source_url = None

    return NormalizedEvent(
        source_event_id=source_event.id,
        technology_mention_text=technology_mention_text,
        resolved_technology_id=technology_id,
        event_type="discussion_mention",
        occurred_at=occurred_at,
        summary_text=title.strip(),
        source_url=source_url,
    )


async def normalize_hn_events(
    db: AsyncSession,
    technology_id: uuid.UUID,
    source_event_ids: list[uuid.UUID],
) -> int:
    """Normalize selected HN events for the known Phase 1 technology."""
    if not source_event_ids:
        return 0

    result = await db.execute(
        select(SourceEvent)
        .join(Source, SourceEvent.source_id == Source.id)
        .where(
            SourceEvent.id.in_(source_event_ids),
            Source.type == "hn",
        )
    )
    source_events = result.scalars().all()
    if not source_events:
        return 0

    technology_name = await db.scalar(
        select(Technology.canonical_name).where(
            Technology.id == technology_id
        )
    )
    if not isinstance(technology_name, str) or not technology_name.strip():
        raise LookupError(f"Technology {technology_id} was not found.")

    normalized_records = []
    for event in source_events:
        normalized_event = normalize_hn_event(
            event,
            technology_id,
            technology_name,
        )
        if normalized_event is None:
            continue
        normalized_records.append(
            {
                "source_event_id": normalized_event.source_event_id,
                "technology_mention_text": normalized_event.technology_mention_text,
                "resolved_technology_id": normalized_event.resolved_technology_id,
                "event_type": normalized_event.event_type,
                "occurred_at": normalized_event.occurred_at,
                "summary_text": normalized_event.summary_text,
                "source_url": normalized_event.source_url,
            }
        )

    if not normalized_records:
        return 0

    inserted_count = 0
    for start in range(0, len(normalized_records), NORMALIZATION_INSERT_BATCH_SIZE):
        statement = insert(NormalizedEvent).values(
            normalized_records[start : start + NORMALIZATION_INSERT_BATCH_SIZE]
        )
        statement = statement.on_conflict_do_nothing(
            index_elements=["source_event_id"]
        )
        result = await db.execute(statement)
        inserted_count += max(0, int(result.rowcount or 0))

    await db.commit()
    return inserted_count


async def normalize_hn_scoped_events(db: AsyncSession) -> int:
    """Normalize pending HN rows using their persisted technology discovery scope.

    The HN scope is an explicit, deterministic technology attribution. The
    event still stores technology_mention_text separately from its resolved FK.
    A raw event discovered by multiple scopes uses the earliest association;
    existing normalized rows are never reassigned.
    """
    statement = (
        select(SourceEvent, Technology.id, Technology.canonical_name)
        .join(Source, SourceEvent.source_id == Source.id)
        .join(
            SourceEventScope,
            SourceEventScope.source_event_id == SourceEvent.id,
        )
        .join(
            Technology,
            and_(
                Technology.slug == SourceEventScope.scope_key,
                Technology.status == "active",
            ),
        )
        .outerjoin(
            NormalizedEvent,
            NormalizedEvent.source_event_id == SourceEvent.id,
        )
        .where(
            Source.type == "hn",
            NormalizedEvent.id.is_(None),
        )
        .order_by(
            SourceEventScope.recorded_at.asc(),
            SourceEventScope.scope_key.asc(),
            SourceEvent.id.asc(),
        )
    )
    result = await db.execute(statement)
    scoped_rows = result.all()

    normalized_records = []
    seen_source_event_ids: set[uuid.UUID] = set()
    for source_event, technology_id, technology_name in scoped_rows:
        if source_event.id in seen_source_event_ids:
            continue
        seen_source_event_ids.add(source_event.id)

        normalized_event = normalize_hn_event(
            source_event,
            technology_id,
            technology_name,
        )
        if normalized_event is None:
            continue

        normalized_records.append(
            {
                "source_event_id": normalized_event.source_event_id,
                "technology_mention_text": normalized_event.technology_mention_text,
                "resolved_technology_id": normalized_event.resolved_technology_id,
                "event_type": normalized_event.event_type,
                "occurred_at": normalized_event.occurred_at,
                "summary_text": normalized_event.summary_text,
                "source_url": normalized_event.source_url,
            }
        )

    if not normalized_records:
        return 0

    inserted_count = 0
    for start in range(0, len(normalized_records), NORMALIZATION_INSERT_BATCH_SIZE):
        batch = normalized_records[start : start + NORMALIZATION_INSERT_BATCH_SIZE]
        statement = insert(NormalizedEvent).values(batch)
        statement = statement.on_conflict_do_nothing(
            index_elements=["source_event_id"]
        )
        result = await db.execute(statement)
        inserted_count += max(0, int(result.rowcount or 0))

    await db.commit()
    return inserted_count
