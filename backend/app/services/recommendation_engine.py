"""Deterministic per-user relevance and recommendation generation."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable

import re

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.career_profile import CareerProfile
from app.models.recommendation import Recommendation
from app.models.recommendation_history import RecommendationHistory
from app.models.scoring_config import ScoringConfig
from app.models.signal_snapshot import SignalSnapshot
from app.models.technology import Technology
from app.models.technology_relationship import TechnologyRelationship
from app.models.user import User
from app.models.user_skill import UserSkill


EXPERIENCE_BUDGET_HOURS = {
    "junior": 40.0,
    "mid": 60.0,
    "senior": 100.0,
}

# Common profile phrases are mapped to the canonical tags already used by the
# technology catalogue. This keeps the §J intersection deterministic while
# preventing inputs such as "AI engineering" from missing the "ai" tag.
DOMAIN_TAG_ALIASES: dict[str, tuple[str, ...]] = {
    "ai": ("ai",),
    "ai ml": ("ai", "machine-learning"),
    "artificial intelligence": ("ai",),
    "applied ai": ("ai",),
    "ai engineering": ("ai",),
    "ai infrastructure": ("ai", "infrastructure"),
    "machine learning": ("ai", "machine-learning"),
    "ml": ("ai", "machine-learning"),
    "generative ai": ("ai", "llm"),
    "genai": ("ai", "llm"),
    "large language models": ("ai", "llm"),
    "llm": ("ai", "llm"),
    "llm engineering": ("ai", "llm"),
    "backend": ("backend",),
    "back end": ("backend",),
    "backend engineering": ("backend",),
    "server side": ("backend",),
    "api development": ("api", "backend"),
    "api design": ("api", "backend"),
    "frontend": ("frontend",),
    "front end": ("frontend",),
    "frontend engineering": ("frontend",),
    "web development": ("web", "frontend"),
    "cloud": ("cloud",),
    "cloud computing": ("cloud",),
    "cloud engineering": ("cloud", "platform"),
    "platform engineering": ("platform", "cloud"),
    "devops": ("devops",),
    "devops engineering": ("devops",),
    "data engineering": ("data", "analytics"),
    "data science": ("data", "ai", "machine-learning"),
    "analytics engineering": ("analytics", "data"),
    "distributed systems": ("distributed",),
    "system design": ("systems", "distributed", "backend"),
    "database engineering": ("database", "sql"),
    "databases": ("database",),
    "observability": ("observability",),
    "site reliability engineering": ("observability", "devops", "platform"),
    "mobile development": ("mobile",),
    "mobile": ("mobile",),
    "security engineering": ("security", "platform"),
}


def _normalise_profile_phrase(value: str) -> str:
    phrase = value.casefold().strip()
    phrase = re.sub(r"[_/]+", " ", phrase)
    phrase = re.sub(r"[^a-z0-9+#. -]+", " ", phrase)
    return " ".join(phrase.split())


def _expand_profile_tags(values: Iterable[str]) -> set[str]:
    tags: set[str] = set()
    for value in values:
        if not isinstance(value, str) or not value.strip():
            continue
        phrase = _normalise_profile_phrase(value)
        mapped = DOMAIN_TAG_ALIASES.get(phrase)
        if mapped:
            tags.update(mapped)
        else:
            tags.add(phrase.replace(" ", "-"))
    return tags


def _career_goal_domain_tags(career_goal: str | None) -> set[str]:
    if not isinstance(career_goal, str) or not career_goal.strip():
        return set()
    goal = _normalise_profile_phrase(career_goal)
    result: set[str] = set()
    # Match whole phrases only: "AI" must not match a substring such as "remain".
    for phrase, canonical_tags in DOMAIN_TAG_ALIASES.items():
        pattern = r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])"
        if re.search(pattern, goal):
            result.update(canonical_tags)
    return result


@dataclass(frozen=True)
class RelevanceComponents:
    domain_match: float
    skill_adjacency: float
    learning_effort_penalty: float
    affinity_adjustment: float
    relevance_score: float
    mastered: bool
    already_learning: bool


@dataclass(frozen=True)
class RecommendationRunSummary:
    user_id: uuid.UUID
    recommendation_date: date
    technologies_examined: int
    recommendations_written: int
    category_counts: dict[str, int]
    mastered_skipped: int
    without_signal_skipped: int


def calculate_skill_adjacency(
    technology_id: uuid.UUID,
    skill_ids: set[uuid.UUID],
    relationships: Iterable[tuple[uuid.UUID, uuid.UUID, float]],
) -> float:
    """Return the strongest one- or two-hop adjacency to a user's skills."""
    if technology_id in skill_ids:
        return 1.0

    graph: dict[uuid.UUID, list[tuple[uuid.UUID, float]]] = {}
    for left, right, strength in relationships:
        bounded_strength = max(0.0, min(1.0, float(strength)))
        graph.setdefault(left, []).append((right, bounded_strength))
        graph.setdefault(right, []).append((left, bounded_strength))

    best = 0.0
    for skill_id in skill_ids:
        direct = graph.get(skill_id, [])
        for neighbor_id, strength in direct:
            if neighbor_id == technology_id:
                best = max(best, 0.7 * strength)
                continue
            for second_id, second_strength in graph.get(neighbor_id, []):
                if second_id == technology_id and second_id != skill_id:
                    best = max(best, 0.4 * strength * second_strength)
    return best


def calculate_personal_relevance(
    *,
    technology_id: uuid.UUID,
    domain_tags: list[str],
    target_domains: list[str],
    interests: list[str],
    career_goal: str | None = None,
    skill_ids: set[uuid.UUID],
    relationships: Iterable[tuple[uuid.UUID, uuid.UUID, float]],
    learning_effort_hours_estimate: int | None,
    experience_level: str,
    affinity_adjustment: float = 0.0,
    pending_skill_ids: set[uuid.UUID] | None = None,
) -> RelevanceComponents:
    """Apply the locked §J relevance formula; no LLM is involved."""
    normalized_tags = {
        value.strip().casefold()
        for value in domain_tags
        if isinstance(value, str) and value.strip()
    }
    profile_tags = _expand_profile_tags((*target_domains, *interests))
    # Career goals enrich the explicit profile only when they contain a
    # recognised domain phrase. Whole-phrase matching avoids "AI" matching
    # unrelated words such as "remain".
    profile_tags.update(_career_goal_domain_tags(career_goal))
    domain_match = (
        len(normalized_tags & profile_tags) / len(normalized_tags)
        if normalized_tags
        else 0.0
    )

    all_skill_ids = set(skill_ids)
    pending_ids = set(pending_skill_ids or set())
    all_skill_ids.update(pending_ids)
    mastered = technology_id in skill_ids
    already_learning = technology_id in pending_ids

    skill_adjacency = calculate_skill_adjacency(
        technology_id,
        all_skill_ids,
        relationships,
    )

    experience_budget = EXPERIENCE_BUDGET_HOURS.get(experience_level)
    if experience_budget is None:
        raise ValueError("Experience level must be junior, mid or senior.")

    # An unknown effort estimate receives the conservative maximum penalty;
    # missing metadata must not make an unfamiliar technology look effortless.
    effort_hours = (
        float(learning_effort_hours_estimate)
        if learning_effort_hours_estimate is not None
        else experience_budget
    )
    if effort_hours < 0:
        raise ValueError("Learning effort estimate cannot be negative.")
    learning_penalty = min(1.0, effort_hours / experience_budget)
    affinity = max(-0.3, min(0.3, float(affinity_adjustment)))

    score = max(
        0.0,
        min(
            100.0,
            100.0
            * (
                0.45 * domain_match
                + 0.35 * skill_adjacency
                + 0.20 * (1.0 - learning_penalty)
            )
            + 100.0 * affinity,
        ),
    )
    return RelevanceComponents(
        domain_match=float(domain_match),
        skill_adjacency=float(skill_adjacency),
        learning_effort_penalty=float(learning_penalty),
        affinity_adjustment=float(affinity),
        relevance_score=float(score),
        mastered=mastered,
        already_learning=already_learning,
    )


def assign_recommendation_category(
    *,
    signal_score: float,
    relevance_score: float,
    confidence: float,
    hype_score: float,
    config: dict[str, Any],
) -> str:
    """Apply versioned category boundaries from scoring_config."""
    learn = config.get("learn_now", {})
    watch = config.get("watch", {})
    later = config.get("later", {})
    hype = config.get("hype_risk", {})

    if (
        signal_score >= float(learn.get("signal_min", 75.0))
        and relevance_score >= float(learn.get("relevance_min", 65.0))
        and confidence >= float(learn.get("confidence_min", 0.60))
    ):
        return "LEARN_NOW"
    if (
        hype_score > float(config.get("hype_threshold", 25.0))
        and relevance_score < float(hype.get("relevance_max", 50.0))
    ):
        return "HYPE_RISK"
    if (
        signal_score >= float(watch.get("signal_min", 55.0))
        and (
            relevance_score >= float(watch.get("relevance_min", 45.0))
            or confidence < float(watch.get("confidence_watch_below", 0.60))
        )
    ):
        return "WATCH"
    if relevance_score < float(later.get("relevance_max", 40.0)):
        return "LATER"
    return "WATCH"


async def _active_scoring_config(
    db: AsyncSession,
) -> tuple[int, dict[str, Any]]:
    scoring_config = await db.scalar(
        select(ScoringConfig)
        .where(ScoringConfig.is_active.is_(True))
        .order_by(ScoringConfig.version.desc())
        .limit(1)
    )
    if scoring_config is None:
        raise LookupError("No active scoring_config exists.")
    return scoring_config.version, dict(scoring_config.config)


async def generate_user_recommendations(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    recommendation_date: date | None = None,
    affinity_by_domain: dict[str, float] | None = None,
) -> RecommendationRunSummary:
    """Persist deterministic recommendations for one user and one UTC date."""
    user = await db.scalar(
        select(User).where(User.id == user_id, User.is_active.is_(True))
    )
    if user is None:
        raise LookupError("Active user was not found.")

    profile = await db.scalar(
        select(CareerProfile).where(CareerProfile.user_id == user_id)
    )
    if profile is None:
        raise LookupError("Career profile was not found for this user.")

    config_version, config = await _active_scoring_config(db)
    today = recommendation_date or datetime.now(timezone.utc).date()
    affinity_by_domain = affinity_by_domain or {}

    skills = list(
        await db.scalars(select(UserSkill).where(UserSkill.user_id == user_id))
    )
    current_skill_ids = {
        skill.technology_id for skill in skills if skill.status == "current"
    }
    pending_skill_ids = {
        skill.technology_id for skill in skills if skill.status == "pending"
    }

    # A skill may have been recommended before the user marked it as current
    # or learning. Remove that stale current-day row in the same transaction;
    # skipping it in the loop alone would leave the old recommendation visible.
    excluded_skill_ids = current_skill_ids | pending_skill_ids
    if excluded_skill_ids:
        await db.execute(
            delete(Recommendation).where(
                Recommendation.user_id == user_id,
                Recommendation.recommendation_date == today,
                Recommendation.technology_id.in_(excluded_skill_ids),
            )
        )

    relationship_rows = list(
        (
            await db.execute(
                select(
                    TechnologyRelationship.technology_id_a,
                    TechnologyRelationship.technology_id_b,
                    TechnologyRelationship.strength,
                )
            )
        ).all()
    )
    relationships = [
        (row[0], row[1], float(row[2]))
        for row in relationship_rows
    ]

    technologies = list(
        await db.scalars(
            select(Technology)
            .where(Technology.status == "active")
            .order_by(Technology.canonical_name.asc())
        )
    )
    if not technologies:
        return RecommendationRunSummary(
            user_id,
            today,
            0,
            0,
            {},
            0,
            0,
        )

    snapshots = list(
        await db.scalars(
            select(SignalSnapshot)
            .where(SignalSnapshot.formula_version == "signal_v1")
            .order_by(
                SignalSnapshot.window_end.desc(),
                SignalSnapshot.computed_at.desc(),
            )
        )
    )
    snapshot_by_technology: dict[uuid.UUID, SignalSnapshot] = {}
    for snapshot in snapshots:
        snapshot_by_technology.setdefault(snapshot.technology_id, snapshot)

    categories: dict[str, int] = {}
    written = 0
    mastered_skipped = 0
    without_signal_skipped = 0

    for technology in technologies:
        if technology.id in current_skill_ids or technology.id in pending_skill_ids:
            mastered_skipped += 1
            continue

        snapshot = snapshot_by_technology.get(technology.id)
        if snapshot is None:
            without_signal_skipped += 1
            continue

        primary_domain = (
            technology.domain_tags[0].strip().casefold()
            if technology.domain_tags
            else ""
        )
        affinity_adjustment = float(affinity_by_domain.get(primary_domain, 0.0))

        relevance = calculate_personal_relevance(
            technology_id=technology.id,
            domain_tags=technology.domain_tags,
            target_domains=profile.target_domains,
            interests=profile.interests,
            career_goal=profile.career_goal,
            skill_ids=current_skill_ids,
            pending_skill_ids=pending_skill_ids,
            relationships=relationships,
            learning_effort_hours_estimate=technology.learning_effort_hours_estimate,
            experience_level=profile.experience_level,
            affinity_adjustment=affinity_adjustment,
        )
        signal_score = float(snapshot.final_score)
        confidence = float(snapshot.confidence or 0.0)
        hype_score = float(snapshot.hype_score or 0.0)
        category = assign_recommendation_category(
            signal_score=signal_score,
            relevance_score=relevance.relevance_score,
            confidence=confidence,
            hype_score=hype_score,
            config=config,
        )

        reasoning = (
            f"{technology.canonical_name} has a signal score of {signal_score:.1f} "
            f"with {confidence:.0%} evidence confidence. Personal relevance is "
            f"{relevance.relevance_score:.1f}/100 "
            f"(domain match {relevance.domain_match:.0%}, "
            f"skill adjacency {relevance.skill_adjacency:.1f}, "
            f"learning effort penalty {relevance.learning_effort_penalty:.0%})."
        )

        existing = await db.scalar(
            select(Recommendation)
            .where(
                Recommendation.user_id == user_id,
                Recommendation.technology_id == technology.id,
                Recommendation.recommendation_date == today,
            )
            .with_for_update()
        )
        previous_category = existing.category if existing is not None else None

        statement = insert(Recommendation).values(
            user_id=user_id,
            technology_id=technology.id,
            signal_snapshot_id=snapshot.id,
            category=category,
            signal_score=signal_score,
            relevance_score=relevance.relevance_score,
            confidence=confidence,
            hype_score=hype_score,
            reasoning_text=reasoning,
            scoring_config_version=config_version,
            recommendation_date=today,
        )
        statement = statement.on_conflict_do_update(
            index_elements=["user_id", "technology_id", "recommendation_date"],
            set_={
                "signal_snapshot_id": snapshot.id,
                "category": category,
                "signal_score": signal_score,
                "relevance_score": relevance.relevance_score,
                "confidence": confidence,
                "hype_score": hype_score,
                "reasoning_text": reasoning,
                "scoring_config_version": config_version,
                "updated_at": datetime.now(timezone.utc),
            },
        )
        await db.execute(statement)

        if previous_category != category:
            db.add(
                RecommendationHistory(
                    user_id=user_id,
                    technology_id=technology.id,
                    previous_category=previous_category,
                    new_category=category,
                )
            )

        categories[category] = categories.get(category, 0) + 1
        written += 1

    await db.commit()
    return RecommendationRunSummary(
        user_id=user_id,
        recommendation_date=today,
        technologies_examined=len(technologies),
        recommendations_written=written,
        category_counts=categories,
        mastered_skipped=mastered_skipped,
        without_signal_skipped=without_signal_skipped,
    )
