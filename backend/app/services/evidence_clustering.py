"""Link semantically duplicate events into corroborated evidence clusters."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.evidence_cluster import EvidenceCluster
from app.models.normalized_event import NormalizedEvent
from app.models.source_event import SourceEvent


SEMANTIC_DUPLICATE_SIMILARITY = 0.92
SEMANTIC_LOOKBACK_DAYS = 14


def is_semantic_duplicate_distance(cosine_distance: float) -> bool:
    if cosine_distance < 0.0 or cosine_distance > 2.0:
        raise ValueError("Cosine distance must be between 0 and 2.")
    return cosine_distance < (1.0 - SEMANTIC_DUPLICATE_SIMILARITY)


@dataclass(frozen=True)
class ClusteringSummary:
    examined: int
    linked_existing: int
    clusters_created: int
    skipped_unresolved: int


async def cluster_pending_evidence(
    db: AsyncSession,
    *,
    limit: int = 500,
) -> ClusteringSummary:
    """Assign resolved events with embeddings to existing/new evidence clusters.

    Exact raw events remain separate and clickable. Similarity only links them;
    it never deletes or merges source provenance.
    """
    if limit < 1:
        raise ValueError("Cluster batch limit must be positive.")

    result = await db.scalars(
        select(NormalizedEvent)
        .where(
            NormalizedEvent.resolved_technology_id.is_not(None),
            NormalizedEvent.summary_embedding.is_not(None),
            NormalizedEvent.evidence_cluster_id.is_(None),
            NormalizedEvent.event_type.in_(
                ("discussion_mention", "release_announcement", "job_posting")
            ),
        )
        .order_by(NormalizedEvent.occurred_at.asc(), NormalizedEvent.id.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    events = list(result)

    linked_existing = 0
    clusters_created = 0
    skipped_unresolved = 0

    for event in events:
        if (
            event.resolved_technology_id is None
            or event.summary_embedding is None
        ):
            skipped_unresolved += 1
            continue

        distance = NormalizedEvent.summary_embedding.cosine_distance(
            event.summary_embedding
        )
        nearest_result = await db.execute(
            select(
                NormalizedEvent.evidence_cluster_id,
                distance.label("cosine_distance"),
            )
            .where(
                NormalizedEvent.id != event.id,
                NormalizedEvent.resolved_technology_id
                == event.resolved_technology_id,
                NormalizedEvent.evidence_cluster_id.is_not(None),
                NormalizedEvent.summary_embedding.is_not(None),
                NormalizedEvent.occurred_at
                >= event.occurred_at - timedelta(days=SEMANTIC_LOOKBACK_DAYS),
                NormalizedEvent.occurred_at <= event.occurred_at,
            )
            .order_by("cosine_distance")
            .limit(1)
        )
        nearest = nearest_result.first()

        cluster_id = None
        if nearest is not None and is_semantic_duplicate_distance(
            float(nearest.cosine_distance)
        ):
            cluster_id = nearest.evidence_cluster_id
            linked_existing += 1
        else:
            cluster = EvidenceCluster(
                technology_id=event.resolved_technology_id,
                canonical_summary=event.summary_text[:1_000],
                first_seen_at=event.occurred_at,
                last_seen_at=event.occurred_at,
                source_count=1,
            )
            db.add(cluster)
            await db.flush()
            cluster_id = cluster.id
            clusters_created += 1

        await db.execute(
            update(NormalizedEvent)
            .where(
                NormalizedEvent.id == event.id,
                NormalizedEvent.evidence_cluster_id.is_(None),
            )
            .values(evidence_cluster_id=cluster_id)
        )

        aggregate = await db.execute(
            select(
                func.min(NormalizedEvent.occurred_at),
                func.max(NormalizedEvent.occurred_at),
                func.count(func.distinct(SourceEvent.source_id)),
            )
            .join(
                SourceEvent,
                NormalizedEvent.source_event_id == SourceEvent.id,
            )
            .where(NormalizedEvent.evidence_cluster_id == cluster_id)
        )
        first_seen, last_seen, source_count = aggregate.one()
        await db.execute(
            update(EvidenceCluster)
            .where(EvidenceCluster.id == cluster_id)
            .values(
                first_seen_at=first_seen,
                last_seen_at=last_seen,
                source_count=int(source_count or 0),
            )
        )

    if events:
        await db.commit()

    return ClusteringSummary(
        examined=len(events),
        linked_existing=linked_existing,
        clusters_created=clusters_created,
        skipped_unresolved=skipped_unresolved,
    )
