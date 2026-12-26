"""Human-reviewed candidate decisions for the canonical technology catalogue."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Literal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.normalized_event import NormalizedEvent
from app.models.technology import Technology
from app.models.technology_alias import TechnologyAlias
from app.models.technology_candidate import TechnologyCandidate


CandidateAction = Literal["approve_alias", "create_technology", "reject"]


@dataclass(frozen=True)
class CandidateReviewResult:
    candidate_id: uuid.UUID
    status: str
    technology_id: uuid.UUID | None
    resolved_event_count: int


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
    if not slug:
        raise ValueError("A valid technology slug could not be derived.")
    return slug[:120]


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def review_technology_candidate(
    db: AsyncSession,
    candidate_id: uuid.UUID,
    *,
    action: CandidateAction,
    technology_id: uuid.UUID | None = None,
    canonical_name: str | None = None,
    slug: str | None = None,
    description: str | None = None,
    domain_tags: list[str] | None = None,
    learning_effort_hours_estimate: int | None = None,
    now_factory: Callable[[], datetime] = _now_utc,
) -> CandidateReviewResult:
    """Approve a known alias, create a technology after human approval, or reject.

    The operation is idempotency guarded by the candidate's pending status and
    resolves all still-unresolved normalized events sharing the normalized
    mention key. The LLM itself never calls this function.
    """
    now = now_factory()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Candidate review clock must be timezone-aware.")

    candidate = await db.scalar(
        select(TechnologyCandidate)
        .where(TechnologyCandidate.id == candidate_id)
        .with_for_update()
    )
    if candidate is None:
        raise LookupError("Technology candidate was not found.")
    if candidate.status != "pending":
        raise ValueError(
            f"Technology candidate is already {candidate.status!r}; only pending candidates can be reviewed."
        )

    if action == "reject":
        candidate.status = "rejected"
        candidate.reviewed_at = now
        await db.flush()
        result = await db.execute(
            update(NormalizedEvent)
            .where(
                func.regexp_replace(
                    func.lower(func.trim(NormalizedEvent.technology_mention_text)),
                    r"\s+",
                    " ",
                    "g",
                ) == candidate.mention_key,
                NormalizedEvent.resolved_technology_id.is_(None),
            )
            .values(
                resolution_method="manual_reject",
                resolution_confidence=candidate.confidence,
            )
        )
        await db.commit()
        return CandidateReviewResult(
            candidate_id=candidate.id,
            status=candidate.status,
            technology_id=None,
            resolved_event_count=max(0, int(result.rowcount or 0)),
        )

    if action == "approve_alias":
        selected_technology_id = technology_id or candidate.matched_technology_id
        if selected_technology_id is None:
            raise ValueError(
                "Approving an alias requires a selected existing technology."
            )
        technology = await db.scalar(
            select(Technology).where(
                Technology.id == selected_technology_id,
                Technology.status == "active",
            )
        )
        if technology is None:
            raise LookupError("The selected active technology was not found.")

    elif action == "create_technology":
        selected_name = (canonical_name or candidate.suggested_canonical_name or "").strip()
        if len(selected_name) < 2:
            raise ValueError(
                "Creating a technology requires a canonical_name of at least two characters."
            )
        selected_slug = (slug or _slugify(selected_name)).strip().casefold()
        technology = Technology(
            canonical_name=selected_name,
            slug=selected_slug,
            description=description,
            domain_tags=domain_tags or [],
            learning_effort_hours_estimate=learning_effort_hours_estimate,
            status="active",
        )
        db.add(technology)
        await db.flush()
        selected_technology_id = technology.id
    else:
        raise ValueError(f"Unsupported candidate action: {action}")

    # The raw mention becomes an alias only after a human explicitly approves it.
    alias_insert = insert(TechnologyAlias).values(
        technology_id=selected_technology_id,
        alias_text=candidate.mention_text,
    )
    alias_insert = alias_insert.on_conflict_do_nothing(
        index_elements=["alias_text"]
    )
    await db.execute(alias_insert)

    resolved_result = await db.execute(
        update(NormalizedEvent)
        .where(
            func.regexp_replace(
                func.lower(func.trim(NormalizedEvent.technology_mention_text)),
                r"\s+",
                " ",
                "g",
            ) == candidate.mention_key,
            NormalizedEvent.resolved_technology_id.is_(None),
        )
        .values(
            resolved_technology_id=selected_technology_id,
            resolution_confidence=1.0,
            resolution_method="manual_review",
        )
    )

    candidate.status = "approved"
    candidate.matched_technology_id = selected_technology_id
    candidate.reviewed_at = now
    candidate.updated_at = now
    await db.commit()

    return CandidateReviewResult(
        candidate_id=candidate.id,
        status=candidate.status,
        technology_id=selected_technology_id,
        resolved_event_count=max(0, int(resolved_result.rowcount or 0)),
    )
