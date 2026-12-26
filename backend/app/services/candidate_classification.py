"""LLM fallback for unresolved mentions; canonical taxonomy changes stay human-reviewed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.llm_client import LLMClient
from app.models.llm_usage import LLMUsage
from app.models.normalized_event import NormalizedEvent
from app.models.technology import Technology
from app.models.technology_candidate import TechnologyCandidate
from app.services.entity_resolution import normalize_mention_key


@dataclass(frozen=True)
class CandidateClassificationSummary:
    events_examined: int
    mentions_classified: int
    candidates_created_or_updated: int
    provider_failures: int
    skipped_no_provider: int


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def classify_unresolved_mentions(
    db: AsyncSession,
    *,
    batch_size: int = 25,
    llm_client: LLMClient | None = None,
    now_factory: Callable[[], datetime] = _now_utc,
) -> CandidateClassificationSummary:
    """Classify a bounded set of unresolved mention groups into the review queue.

    Events are marked llm_candidate only after a valid classification and a
    candidate row are persisted. Provider failure leaves them naturally retryable.
    The service never inserts or approves a canonical technology.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be positive.")

    client = llm_client or LLMClient()
    result = await db.scalars(
        select(NormalizedEvent)
        .where(
            NormalizedEvent.resolved_technology_id.is_(None),
            NormalizedEvent.resolution_method.is_(None),
        )
        .order_by(NormalizedEvent.normalized_at.asc(), NormalizedEvent.id.asc())
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    pending = list(result)
    if not pending:
        return CandidateClassificationSummary(0, 0, 0, 0, 0)

    groups: dict[str, list[NormalizedEvent]] = {}
    for event in pending:
        mention_key = normalize_mention_key(event.technology_mention_text)
        if mention_key:
            groups.setdefault(mention_key, []).append(event)

    classified_mentions = 0
    candidates_written = 0
    provider_failures = 0
    skipped_no_provider = 0
    now = now_factory()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Candidate classification clock must be timezone-aware.")

    for mention_key, events in groups.items():
        mention = events[0].technology_mention_text.strip()
        context = events[0].summary_text[:1_000]
        outcome = await client.classify(mention, context)

        first_event_id = events[0].id
        if not outcome.configured:
            skipped_no_provider += 1
            continue

        for attempt in outcome.attempts:
            db.add(
                LLMUsage(
                    provider=attempt.provider,
                    model=attempt.model,
                    task="entity_resolution",
                    normalized_event_id=first_event_id,
                    input_tokens=attempt.input_tokens,
                    output_tokens=attempt.output_tokens,
                    estimated_cost_usd=None,
                    latency_ms=attempt.latency_ms,
                    success=attempt.success,
                    error_type=attempt.error_type,
                )
            )

        classification = outcome.classification
        if classification is None:
            provider_failures += 1
            continue

        matched_technology_id = None
        suggested_name = (
            classification.suggested_canonical_name.strip()
            if classification.suggested_canonical_name
            else None
        )
        if classification.is_known_alias and suggested_name:
            matched_technology_id = await db.scalar(
                select(Technology.id).where(
                    func.lower(Technology.canonical_name)
                    == suggested_name.casefold(),
                    Technology.status == "active",
                )
            )

        candidate_insert = insert(TechnologyCandidate).values(
            mention_key=mention_key,
            mention_text=mention,
            suggested_canonical_name=suggested_name,
            matched_technology_id=matched_technology_id,
            is_known_alias=classification.is_known_alias,
            is_new_technology=classification.is_new_technology,
            is_noise=classification.is_noise,
            confidence=classification.confidence,
            reasoning=classification.reasoning,
            status="pending",
            first_normalized_event_id=first_event_id,
            occurrence_count=len(events),
            created_at=now,
            updated_at=now,
        )
        candidate_insert = candidate_insert.on_conflict_do_update(
            index_elements=["mention_key"],
            set_={
                "occurrence_count": (
                    TechnologyCandidate.occurrence_count + len(events)
                ),
                "updated_at": now,
            },
        ).returning(TechnologyCandidate.id)
        candidate_id = await db.scalar(candidate_insert)

        await db.execute(
            update(NormalizedEvent)
            .where(
                NormalizedEvent.id.in_([event.id for event in events]),
                NormalizedEvent.resolved_technology_id.is_(None),
                NormalizedEvent.resolution_method.is_(None),
            )
            .values(
                resolution_confidence=classification.confidence,
                resolution_method="llm_candidate",
            )
        )

        if candidate_id is not None:
            # Link successful usage to the durable candidate row.
            latest_usage = (
                select(LLMUsage.id)
                .where(
                    LLMUsage.normalized_event_id == first_event_id,
                    LLMUsage.task == "entity_resolution",
                    LLMUsage.technology_candidate_id.is_(None),
                    LLMUsage.success.is_(True),
                )
                .order_by(LLMUsage.created_at.desc(), LLMUsage.id.desc())
                .limit(1)
                .scalar_subquery()
            )
            await db.execute(
                update(LLMUsage)
                .where(LLMUsage.id == latest_usage)
                .values(technology_candidate_id=candidate_id)
            )

        classified_mentions += 1
        candidates_written += 1

    if classified_mentions or provider_failures:
        await db.commit()
    elif any(not outcome for outcome in []):
        await db.rollback()

    return CandidateClassificationSummary(
        events_examined=len(pending),
        mentions_classified=classified_mentions,
        candidates_created_or_updated=candidates_written,
        provider_failures=provider_failures,
        skipped_no_provider=skipped_no_provider,
    )
