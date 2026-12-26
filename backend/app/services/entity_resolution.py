"""Resolve normalized technology mentions deterministically before any LLM fallback."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.normalized_event import NormalizedEvent
from app.models.technology_alias import TechnologyAlias


FUZZY_MINIMUM_SIMILARITY = 0.60
FUZZY_MINIMUM_MARGIN = 0.10


@dataclass(frozen=True)
class ResolutionSummary:
    examined: int
    exact_matches: int
    fuzzy_matches: int
    unresolved: int


def normalize_mention_key(value: str) -> str:
    """Normalize whitespace/case for stable alias and candidate identity."""
    return " ".join(value.casefold().split())


def choose_fuzzy_match(
    matches: list[tuple[uuid.UUID, float]],
    minimum_similarity: float = FUZZY_MINIMUM_SIMILARITY,
    minimum_margin: float = FUZZY_MINIMUM_MARGIN,
) -> tuple[uuid.UUID, float] | None:
    """Accept only a sufficiently strong, clearly separated fuzzy winner."""
    if not matches:
        return None
    ordered = sorted(matches, key=lambda item: item[1], reverse=True)
    best_id, best_score = ordered[0]
    if best_score < minimum_similarity:
        return None

    second_score = ordered[1][1] if len(ordered) > 1 else 0.0
    if len(ordered) > 1 and best_score - second_score < minimum_margin:
        return None
    return best_id, float(best_score)


async def _resolve_one(
    db: AsyncSession,
    normalized_event: NormalizedEvent,
) -> tuple[uuid.UUID, float, str] | None:
    mention = normalized_event.technology_mention_text.strip()
    if not mention:
        return None

    exact_result = await db.scalars(
        select(TechnologyAlias.technology_id).where(
            func.lower(TechnologyAlias.alias_text) == mention.casefold()
        )
    )
    exact_ids = set(exact_result.all())
    if len(exact_ids) == 1:
        return next(iter(exact_ids)), 1.0, "exact_alias"
    if len(exact_ids) > 1:
        # Case-insensitive collisions are never auto-resolved.
        return None

    similarity = func.similarity(TechnologyAlias.alias_text, mention)
    fuzzy_result = await db.execute(
        select(
            TechnologyAlias.technology_id,
            func.max(similarity).label("similarity_score"),
        )
        .where(similarity >= FUZZY_MINIMUM_SIMILARITY)
        .group_by(TechnologyAlias.technology_id)
        .order_by(desc("similarity_score"))
        .limit(2)
    )
    matches = [
        (technology_id, float(score))
        for technology_id, score in fuzzy_result.all()
    ]
    selected = choose_fuzzy_match(matches)
    if selected is None:
        return None
    technology_id, confidence = selected
    return technology_id, confidence, "pg_trgm"


async def resolve_pending_events(
    db: AsyncSession,
    *,
    batch_size: int = 500,
) -> ResolutionSummary:
    """Resolve a bounded batch of unresolved normalized rows.

    Exact aliases win. pg_trgm is used only when exact matching fails, and an
    ambiguous/weak fuzzy result is left unresolved for the LLM/candidate path.
    No LLM is called here.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be positive.")

    result = await db.scalars(
        select(NormalizedEvent)
        .where(NormalizedEvent.resolved_technology_id.is_(None))
        .order_by(NormalizedEvent.normalized_at.asc(), NormalizedEvent.id.asc())
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    pending = list(result)

    exact_count = 0
    fuzzy_count = 0
    for normalized_event in pending:
        resolved = await _resolve_one(db, normalized_event)
        if resolved is None:
            continue
        technology_id, confidence, method = resolved
        await db.execute(
            update(NormalizedEvent)
            .where(
                NormalizedEvent.id == normalized_event.id,
                NormalizedEvent.resolved_technology_id.is_(None),
            )
            .values(
                resolved_technology_id=technology_id,
                resolution_confidence=confidence,
                resolution_method=method,
            )
        )
        if method == "exact_alias":
            exact_count += 1
        else:
            fuzzy_count += 1

    if exact_count or fuzzy_count:
        await db.commit()

    return ResolutionSummary(
        examined=len(pending),
        exact_matches=exact_count,
        fuzzy_matches=fuzzy_count,
        unresolved=len(pending) - exact_count - fuzzy_count,
    )
