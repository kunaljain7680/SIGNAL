"""Nightly deterministic recomputation of user-domain affinity from telemetry."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.telemetry_event import TelemetryEvent
from app.models.technology import Technology
from app.models.technology_relationship import TechnologyRelationship
from app.models.user_domain_affinity import UserDomainAffinity


IMPLICIT_AFFINITY_DELTAS = {
    "ignored": -0.05,
    "marked_learning": 0.08,
    "completed_learning": 0.12,
    "saved": 0.025,
}
RELATED_IGNORE_DELTA = -0.02
EXPLICIT_RATING_STEP = 0.10
AFFINITY_MIN = -0.30
AFFINITY_MAX = 0.30


@dataclass(frozen=True)
class AffinityBatchSummary:
    events_examined: int
    events_processed: int
    domains_updated: int
    related_domain_adjustments: int


def clamp_affinity(value: float) -> float:
    return max(AFFINITY_MIN, min(AFFINITY_MAX, float(value)))


def event_affinity_delta(
    event_type: str,
    rating: int | None = None,
) -> float:
    """Map one user action to a bounded domain-affinity delta."""
    if event_type == "explicit_rating":
        if rating is None or isinstance(rating, bool) or not 1 <= rating <= 5:
            raise ValueError("Explicit feedback rating must be an integer from 1 to 5.")
        return (rating - 3) * EXPLICIT_RATING_STEP
    return IMPLICIT_AFFINITY_DELTAS.get(event_type, 0.0)


def primary_domain(domain_tags: list[str] | None) -> str | None:
    for tag in domain_tags or []:
        if isinstance(tag, str) and tag.strip():
            return tag.strip().casefold()
    return None


async def recompute_pending_user_affinity(
    db: AsyncSession,
    *,
    batch_size: int = 1_000,
    now: datetime | None = None,
) -> AffinityBatchSummary:
    """Apply each unprocessed telemetry event once and atomically mark its watermark.

    Ignoring a technology has a smaller negative effect on directly related
    technologies. Views and evidence opens are retained but deliberately neutral.
    """
    if batch_size < 1:
        raise ValueError("Affinity batch size must be positive.")
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("Affinity batch time must be timezone-aware.")
    current_time = current_time.astimezone(timezone.utc)

    result = await db.execute(
        select(TelemetryEvent, Technology)
        .join(Technology, Technology.id == TelemetryEvent.technology_id)
        .where(TelemetryEvent.processed_at.is_(None))
        .order_by(TelemetryEvent.occurred_at.asc(), TelemetryEvent.id.asc())
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    rows = result.all()
    if not rows:
        return AffinityBatchSummary(0, 0, 0, 0)

    technologies_by_id: dict[uuid.UUID, Technology] = {
        technology.id: technology for _, technology in rows
    }
    event_technology_ids = set(technologies_by_id)
    relationships = list(
        (
            await db.execute(
                select(
                    TechnologyRelationship.technology_id_a,
                    TechnologyRelationship.technology_id_b,
                    TechnologyRelationship.strength,
                ).where(
                    (TechnologyRelationship.technology_id_a.in_(event_technology_ids))
                    | (TechnologyRelationship.technology_id_b.in_(event_technology_ids))
                )
            )
        ).all()
    )

    related_by_technology: dict[uuid.UUID, list[tuple[uuid.UUID, float]]] = {}
    for left, right, strength in relationships:
        related_by_technology.setdefault(left, []).append((right, float(strength)))
        related_by_technology.setdefault(right, []).append((left, float(strength)))

    # (user, domain) -> combined delta and number of contributing events.
    aggregate: dict[tuple[uuid.UUID, str], list[float]] = {}
    related_adjustments = 0

    def add_delta(
        user_id: uuid.UUID,
        domain: str | None,
        delta: float,
    ) -> None:
        if not domain or delta == 0:
            return
        slot = aggregate.setdefault((user_id, domain), [0.0, 0.0])
        slot[0] += delta
        slot[1] += 1.0

    for event, technology in rows:
        delta = event_affinity_delta(event.event_type, event.rating)
        domain = primary_domain(technology.domain_tags)
        add_delta(event.user_id, domain, delta)

        if event.event_type == "ignored" and domain is not None:
            seen_related_domains: set[str] = set()
            for related_id, strength in related_by_technology.get(technology.id, []):
                related_technology = technologies_by_id.get(related_id)
                if related_technology is None:
                    related_technology = await db.get(Technology, related_id)
                if related_technology is None:
                    continue
                related_domain = primary_domain(related_technology.domain_tags)
                if (
                    related_domain is None
                    or related_domain == domain
                    or related_domain in seen_related_domains
                ):
                    continue
                seen_related_domains.add(related_domain)
                add_delta(
                    event.user_id,
                    related_domain,
                    RELATED_IGNORE_DELTA * max(0.0, min(1.0, strength)),
                )
                related_adjustments += 1

    if aggregate:
        values = [
            {
                "user_id": user_id,
                "domain_tag": domain,
                "affinity_score": clamp_affinity(delta_and_count[0]),
                "event_count": int(delta_and_count[1]),
                "last_updated_at": current_time,
            }
            for (user_id, domain), delta_and_count in aggregate.items()
        ]
        statement = insert(UserDomainAffinity).values(values)
        statement = statement.on_conflict_do_update(
            index_elements=["user_id", "domain_tag"],
            set_={
                "affinity_score": func.least(
                    AFFINITY_MAX,
                    func.greatest(
                        AFFINITY_MIN,
                        UserDomainAffinity.affinity_score
                        + statement.excluded.affinity_score,
                    ),
                ),
                "event_count": (
                    UserDomainAffinity.event_count + statement.excluded.event_count
                ),
                "last_updated_at": current_time,
            },
        )
        await db.execute(statement)

    event_ids = [event.id for event, _ in rows]
    await db.execute(
        update(TelemetryEvent)
        .where(
            TelemetryEvent.id.in_(event_ids),
            TelemetryEvent.processed_at.is_(None),
        )
        .values(processed_at=current_time)
    )
    await db.commit()

    return AffinityBatchSummary(
        events_examined=len(rows),
        events_processed=len(rows),
        domains_updated=len(aggregate),
        related_domain_adjustments=related_adjustments,
    )
