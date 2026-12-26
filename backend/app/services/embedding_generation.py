"""Generate and persist missing embeddings in bounded, idempotent batches."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.embedding_client import GeminiEmbeddingClient
from app.models.llm_usage import LLMUsage
from app.models.normalized_event import NormalizedEvent
from app.models.technology import Technology


EMBEDDING_BATCH_SIZE = 32


@dataclass(frozen=True)
class EmbeddingBatchSummary:
    embedded: int
    provider_calls: int
    skipped_no_provider: int


async def embed_pending_event_summaries(
    db: AsyncSession,
    *,
    limit: int = EMBEDDING_BATCH_SIZE,
    client: GeminiEmbeddingClient | None = None,
) -> EmbeddingBatchSummary:
    if limit < 1:
        raise ValueError("Embedding batch limit must be positive.")
    provider = client or GeminiEmbeddingClient()
    if not provider.configured:
        return EmbeddingBatchSummary(0, 0, 1)

    result = await db.scalars(
        select(NormalizedEvent)
        .where(
            NormalizedEvent.summary_embedding.is_(None),
            NormalizedEvent.event_type.in_(
                ("discussion_mention", "release_announcement", "job_posting")
            ),
        )
        .order_by(NormalizedEvent.normalized_at.asc(), NormalizedEvent.id.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    events = list(result)
    if not events:
        return EmbeddingBatchSummary(0, 0, 0)

    started = time.perf_counter()
    vectors = await provider.embed_many(
        [event.summary_text for event in events],
        task_type="SEMANTIC_SIMILARITY",
    )
    elapsed = int((time.perf_counter() - started) * 1000)
    if len(vectors) != len(events):
        raise ValueError("Embedding provider response did not match event batch size.")

    for event, vector in zip(events, vectors, strict=True):
        event.summary_embedding = vector

    db.add(
        LLMUsage(
            provider="gemini",
            model=provider.settings.GEMINI_EMBEDDING_MODEL,
            task="event_embeddings",
            input_tokens=None,
            output_tokens=None,
            estimated_cost_usd=None,
            latency_ms=elapsed,
            success=True,
            error_type=None,
        )
    )
    await db.commit()
    return EmbeddingBatchSummary(len(events), 1, 0)


async def embed_pending_technology_descriptions(
    db: AsyncSession,
    *,
    limit: int = EMBEDDING_BATCH_SIZE,
    client: GeminiEmbeddingClient | None = None,
) -> EmbeddingBatchSummary:
    if limit < 1:
        raise ValueError("Embedding batch limit must be positive.")
    provider = client or GeminiEmbeddingClient()
    if not provider.configured:
        return EmbeddingBatchSummary(0, 0, 1)

    result = await db.scalars(
        select(Technology)
        .where(
            Technology.description.is_not(None),
            Technology.description_embedding.is_(None),
        )
        .order_by(Technology.canonical_name.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    technologies = list(result)
    if not technologies:
        return EmbeddingBatchSummary(0, 0, 0)

    started = time.perf_counter()
    vectors = await provider.embed_many(
        [
            f"{technology.canonical_name}: {technology.description}"
            for technology in technologies
        ],
        task_type="SEMANTIC_SIMILARITY",
    )
    elapsed = int((time.perf_counter() - started) * 1000)
    if len(vectors) != len(technologies):
        raise ValueError("Embedding provider response did not match technology batch size.")

    for technology, vector in zip(technologies, vectors, strict=True):
        technology.description_embedding = vector

    db.add(
        LLMUsage(
            provider="gemini",
            model=provider.settings.GEMINI_EMBEDDING_MODEL,
            task="technology_description_embeddings",
            input_tokens=None,
            output_tokens=None,
            estimated_cost_usd=None,
            latency_ms=elapsed,
            success=True,
            error_type=None,
        )
    )
    await db.commit()
    return EmbeddingBatchSummary(len(technologies), 1, 0)
