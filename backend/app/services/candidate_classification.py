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


@dataclass(frozen=True)
class UserTechnologyRequestSummary:
    candidate: TechnologyCandidate | None
    ai_configured: bool
    classification_succeeded: bool
    already_submitted: bool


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

        classification = outcome.classification
        if classification is None:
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
                        success=False,
                        error_type=attempt.error_type,
                    )
                )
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

        for attempt in outcome.attempts:
            db.add(
                LLMUsage(
                    provider=attempt.provider,
                    model=attempt.model,
                    task="entity_resolution",
                    normalized_event_id=first_event_id,
                    technology_candidate_id=(
                        candidate_id if candidate_id is not None and attempt.success else None
                    ),
                    input_tokens=attempt.input_tokens,
                    output_tokens=attempt.output_tokens,
                    estimated_cost_usd=None,
                    latency_ms=attempt.latency_ms,
                    success=attempt.success,
                    error_type=attempt.error_type,
                )
            )

        classified_mentions += 1
        candidates_written += 1

    if classified_mentions or provider_failures:
        await db.commit()

    return CandidateClassificationSummary(
        events_examined=len(pending),
        mentions_classified=classified_mentions,
        candidates_created_or_updated=candidates_written,
        provider_failures=provider_failures,
        skipped_no_provider=skipped_no_provider,
    )

async def create_user_technology_candidate(
    db: AsyncSession,
    mention_text: str,
    context: str | None = None,
    *,
    llm_client: LLMClient | None = None,
    now_factory: Callable[[], datetime] = _now_utc,
) -> UserTechnologyRequestSummary:
    """Classify an explicit user request and persist it for human review.

    pg_trgm handles spelling matches first. The LLM classifies genuinely
    untracked terms when configured. If AI is unavailable, the request is
    still saved as an explicitly unclassified candidate; it is never silently
    promoted into the canonical catalogue.
    """
    mention = " ".join(mention_text.split())
    mention_key = normalize_mention_key(mention)
    if len(mention_key) < 2:
        raise ValueError("Technology name must contain at least two characters.")

    existing = await db.scalar(
        select(TechnologyCandidate).where(
            TechnologyCandidate.mention_key == mention_key
        )
    )
    if existing is not None:
        is_unclassified = (
            existing.confidence == 0.0
            and (existing.reasoning or "").startswith("Unclassified user request:")
        )
        return UserTechnologyRequestSummary(
            candidate=existing,
            ai_configured=not is_unclassified,
            classification_succeeded=not is_unclassified,
            already_submitted=True,
        )

    now = now_factory()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Technology request clock must be timezone-aware.")

    outcome = await (llm_client or LLMClient()).classify(
        mention,
        context or "Explicit technology catalogue request from a SIGNAL user.",
    )
    classification = outcome.classification
    classification_succeeded = classification is not None

    matched_technology_id = None
    if classification is None:
        # The user request remains actionable without pretending the AI
        # classified it. The admin queue permits human creation/rejection.
        suggested_name = mention
        is_known_alias = False
        is_new_technology = True
        is_noise = False
        confidence = 0.0
        reasoning = (
            "Unclassified user request: optional AI classification is "
            "unavailable or returned no result. Verify the name and source "
            "evidence before creating a canonical technology."
        )
    else:
        suggested_name = (
            classification.suggested_canonical_name.strip()
            if classification.suggested_canonical_name
            else None
        )
        is_known_alias = classification.is_known_alias
        is_new_technology = classification.is_new_technology
        is_noise = classification.is_noise
        confidence = classification.confidence
        reasoning = classification.reasoning
        if classification.is_known_alias and suggested_name:
            matched_technology_id = await db.scalar(
                select(Technology.id).where(
                    func.lower(Technology.canonical_name) == suggested_name.casefold(),
                    Technology.status == "active",
                )
            )

    candidate_insert = insert(TechnologyCandidate).values(
        mention_key=mention_key,
        mention_text=mention,
        suggested_canonical_name=suggested_name,
        matched_technology_id=matched_technology_id,
        is_known_alias=is_known_alias,
        is_new_technology=is_new_technology,
        is_noise=is_noise,
        confidence=confidence,
        reasoning=reasoning,
        status="pending",
        first_normalized_event_id=None,
        occurrence_count=1,
        created_at=now,
        updated_at=now,
    )
    candidate_insert = candidate_insert.on_conflict_do_nothing(
        index_elements=["mention_key"]
    ).returning(TechnologyCandidate.id)
    candidate_id = await db.scalar(candidate_insert)
    if candidate_id is None:
        candidate = await db.scalar(
            select(TechnologyCandidate).where(
                TechnologyCandidate.mention_key == mention_key
            )
        )
        if candidate is None:
            raise LookupError("Technology request could not be persisted.")
        candidate_id = candidate.id

    for attempt in outcome.attempts:
        db.add(
            LLMUsage(
                provider=attempt.provider,
                model=attempt.model,
                task="entity_resolution",
                normalized_event_id=None,
                technology_candidate_id=(
                    candidate_id if attempt.success else None
                ),
                input_tokens=attempt.input_tokens,
                output_tokens=attempt.output_tokens,
                estimated_cost_usd=None,
                latency_ms=attempt.latency_ms,
                success=attempt.success,
                error_type=attempt.error_type,
            )
        )

    await db.commit()
    candidate = await db.get(TechnologyCandidate, candidate_id)
    if candidate is None:
        raise LookupError("Technology candidate disappeared after commit.")
    return UserTechnologyRequestSummary(
        candidate=candidate,
        ai_configured=outcome.configured,
        classification_succeeded=classification_succeeded,
        already_submitted=False,
    )
