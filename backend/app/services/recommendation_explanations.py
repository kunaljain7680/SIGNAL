"""Enrich saved recommendation prose without touching numeric scores or categories."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta, timezone
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.recommendation_explanation_client import (
    RecommendationExplanationClient,
)
from app.models.evidence_cluster import EvidenceCluster
from app.models.llm_usage import LLMUsage
from app.models.recommendation import Recommendation
from app.models.recommendation_job import RecommendationJob
from app.models.signal_snapshot import SignalSnapshot
from app.models.technology import Technology


@dataclass(frozen=True)
class ExplanationBatchSummary:
    recommendations_examined: int
    explanations_written: int
    template_fallbacks: int
    skipped_no_provider: int
    provider_failures: int


def format_explanation(explanation: Any) -> str:
    """Convert validated explanation fields into the stable dashboard prose shape."""
    return (
        f"{explanation.headline.strip()}\n\n"
        f"**Why it is trending:** {explanation.why_trending.strip()}\n\n"
        f"**Why it may matter to you:** {explanation.why_relevant.strip()}\n\n"
        f"**What to watch:** {explanation.what_to_watch.strip()}"
    )


async def enrich_recommendation_explanations(
    db: AsyncSession,
    user_id: uuid.UUID,
    recommendation_date: date,
    *,
    recommendation_job_id: uuid.UUID | None = None,
    limit: int = 50,
    client: RecommendationExplanationClient | None = None,
) -> ExplanationBatchSummary:
    """Generate prose from persisted facts; provider failure leaves template text."""
    if limit < 1:
        raise ValueError("Explanation batch size must be positive.")

    provider = client or RecommendationExplanationClient()
    statement = (
        select(Recommendation, Technology, SignalSnapshot)
        .join(Technology, Technology.id == Recommendation.technology_id)
        .outerjoin(
            SignalSnapshot,
            SignalSnapshot.id == Recommendation.signal_snapshot_id,
        )
        .where(
            Recommendation.user_id == user_id,
            Recommendation.recommendation_date == recommendation_date,
        )
        .order_by(
            Recommendation.signal_score.desc(),
            Recommendation.technology_id.asc(),
        )
        .limit(limit)
    )
    rows = (await db.execute(statement)).all()

    written = 0
    template_fallbacks = 0
    skipped_no_provider = 0
    provider_failures = 0

    for recommendation, technology, snapshot in rows:
        if recommendation.reasoning_text and recommendation.reasoning_text.startswith("AI explanation:"):
            continue

        clusters = await db.scalars(
            select(EvidenceCluster)
            .where(EvidenceCluster.technology_id == technology.id)
            .order_by(
                EvidenceCluster.last_seen_at.desc().nullslast(),
                EvidenceCluster.id.asc(),
            )
            .limit(3)
        )
        evidence = [
            {
                "summary": cluster.canonical_summary,
                "source_count": cluster.source_count,
                "last_seen_at": cluster.last_seen_at,
            }
            for cluster in clusters
        ]

        facts = {
            "technology": technology.canonical_name,
            "category": recommendation.category,
            "signal_score": round(float(recommendation.signal_score), 2),
            "relevance_score": round(float(recommendation.relevance_score), 2),
            "confidence": round(float(recommendation.confidence), 3),
            "hype_score": round(float(recommendation.hype_score), 2),
            "domain_tags": technology.domain_tags,
            "learning_effort_hours_estimate": technology.learning_effort_hours_estimate,
            "signal_features": snapshot.raw_features if snapshot else {},
            "signal_components": snapshot.component_scores if snapshot else {},
            "recent_evidence_clusters": evidence,
        }
        outcome = await provider.explain(facts)

        for attempt in outcome.attempts:
            db.add(
                LLMUsage(
                    provider=attempt.provider,
                    model=attempt.model,
                    task="recommendation_explanation",
                    recommendation_job_id=recommendation_job_id,
                    recommendation_id=recommendation.id,
                    input_tokens=attempt.input_tokens,
                    output_tokens=attempt.output_tokens,
                    estimated_cost_usd=None,
                    latency_ms=attempt.latency_ms,
                    success=attempt.success,
                    error_type=attempt.error_type,
                )
            )

        if outcome.explanation is not None:
            recommendation.reasoning_text = (
                "AI explanation:\n" + format_explanation(outcome.explanation)
            )
            written += 1
        elif not outcome.configured:
            skipped_no_provider += 1
            template_fallbacks += 1
        else:
            provider_failures += 1
            template_fallbacks += 1

    if rows:
        await db.commit()

    return ExplanationBatchSummary(
        recommendations_examined=len(rows),
        explanations_written=written,
        template_fallbacks=template_fallbacks,
        skipped_no_provider=skipped_no_provider,
        provider_failures=provider_failures,
    )
