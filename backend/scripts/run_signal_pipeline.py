"""Run SIGNAL's persisted normalization-to-signal pipeline.

Source ingestion is opt-in so analysis can be safely re-run over persisted data.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from dataclasses import asdict
from pathlib import Path
import sys
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import AsyncSessionLocal
from app.services.candidate_classification import classify_unresolved_mentions
from app.services.embedding_generation import (
    embed_pending_event_summaries,
    embed_pending_technology_descriptions,
)
from app.services.entity_resolution import resolve_pending_events
from app.services.evidence_clustering import cluster_pending_evidence
from app.services.github_normalization import normalize_github_scoped_events
from app.services.hn_normalization import normalize_hn_scoped_events
from app.services.remotive_normalization import normalize_remotive_events
from app.services.trend_engine import compute_signal_snapshots
from app.services.user_affinity import recompute_pending_user_affinity
from app.workers.recommendation_worker import run_recommendations_for_active_users
from app.workers.run_once import run_source_once


logger = logging.getLogger("signal.pipeline")


INGESTION_CONNECTORS = ("hn_algolia", "github", "remotive")
MAX_CONCURRENT_INGESTION_SOURCES = 3


async def _ingest_registered_sources(
    *, max_concurrency: int = MAX_CONCURRENT_INGESTION_SOURCES
) -> dict[str, Any]:
    """Run sources concurrently while isolating each provider failure."""
    if max_concurrency < 1:
        raise ValueError("max_concurrency must be positive.")
    semaphore = asyncio.Semaphore(max_concurrency)

    async def run_one(connector_name: str) -> tuple[str, dict[str, Any]]:
        async with semaphore:
            try:
                outcome = await run_source_once(connector_name)
                return connector_name, asdict(outcome)
            except Exception as exc:
                logger.exception("Ingestion failed for %s.", connector_name)
                return connector_name, {
                    "status": "ERROR",
                    "error_type": type(exc).__name__,
                }

    results = await asyncio.gather(
        *(run_one(connector_name) for connector_name in INGESTION_CONNECTORS)
    )
    return dict(results)


async def run_pipeline(
    *,
    include_ingestion: bool = False,
    batch_size: int = 100,
) -> dict[str, Any]:
    if batch_size < 1:
        raise ValueError("batch_size must be positive.")

    summary: dict[str, Any] = {}

    if include_ingestion:
        summary["ingestion"] = await _ingest_registered_sources()

    async with AsyncSessionLocal() as db:
        summary["hn_normalized_inserted"] = await normalize_hn_scoped_events(db)

    async with AsyncSessionLocal() as db:
        summary["github_normalized_inserted"] = await normalize_github_scoped_events(db)

    async with AsyncSessionLocal() as db:
        summary["remotive_normalized_inserted"] = await normalize_remotive_events(db)

    async with AsyncSessionLocal() as db:
        summary["deterministic_resolution"] = asdict(
            await resolve_pending_events(db, batch_size=batch_size)
        )

    async with AsyncSessionLocal() as db:
        summary["llm_candidate_classification"] = asdict(
            await classify_unresolved_mentions(db, batch_size=batch_size)
        )

    # AI-provider failures never block deterministic scoring. Existing vectors
    # and clusters remain usable; new rows wait for the next successful batch.
    async with AsyncSessionLocal() as db:
        try:
            summary["event_embeddings"] = asdict(
                await embed_pending_event_summaries(db, limit=batch_size)
            )
        except Exception as exc:
            logger.exception("Event embedding stage failed; using stored vectors.")
            summary["event_embeddings"] = {
                "status": "ERROR",
                "error_type": type(exc).__name__,
            }

    async with AsyncSessionLocal() as db:
        try:
            summary["technology_embeddings"] = asdict(
                await embed_pending_technology_descriptions(db, limit=batch_size)
            )
        except Exception as exc:
            logger.exception("Technology embedding stage failed.")
            summary["technology_embeddings"] = {
                "status": "ERROR",
                "error_type": type(exc).__name__,
            }

    async with AsyncSessionLocal() as db:
        summary["evidence_clustering"] = asdict(
            await cluster_pending_evidence(db, limit=batch_size)
        )

    async with AsyncSessionLocal() as db:
        summary["trend_engine"] = asdict(await compute_signal_snapshots(db))

    async with AsyncSessionLocal() as db:
        summary["user_affinity"] = asdict(
            await recompute_pending_user_affinity(db, batch_size=batch_size)
        )

    summary["recommendations"] = asdict(
        await run_recommendations_for_active_users()
    )

    return summary


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the persisted SIGNAL normalization-to-signal pipeline."
    )
    parser.add_argument(
        "--ingest",
        action="store_true",
        help="Attempt due ingestion for HN, GitHub and Remotive before analysis.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Maximum records processed by each bounded analysis stage.",
    )
    return parser


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = _parser().parse_args()
    if args.batch_size < 1:
        raise SystemExit("--batch-size must be positive.")
    result = asyncio.run(
        run_pipeline(
            include_ingestion=args.ingest,
            batch_size=args.batch_size,
        )
    )
    print("SIGNAL pipeline result:")
    for stage, stage_result in result.items():
        print(f"{stage}: {stage_result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
