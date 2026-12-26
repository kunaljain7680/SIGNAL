"""Classify unresolved normalized technology mentions into the human review queue."""

import argparse
import asyncio
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import AsyncSessionLocal
from app.services.candidate_classification import classify_unresolved_mentions


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Classify unresolved SIGNAL technology mentions."
    )
    parser.add_argument("--batch-size", type=int, default=25)
    return parser


async def _run(batch_size: int) -> int:
    async with AsyncSessionLocal() as db:
        summary = await classify_unresolved_mentions(
            db,
            batch_size=batch_size,
        )
    print(
        "Candidate classification: "
        f"events_examined={summary.events_examined} "
        f"mentions_classified={summary.mentions_classified} "
        f"candidates_written={summary.candidates_created_or_updated} "
        f"provider_failures={summary.provider_failures} "
        f"skipped_no_provider={summary.skipped_no_provider}"
    )
    return 0 if summary.provider_failures == 0 else 1


def main() -> int:
    args = _parser().parse_args()
    if args.batch_size < 1:
        raise SystemExit("--batch-size must be a positive integer.")
    return asyncio.run(_run(args.batch_size))


if __name__ == "__main__":
    raise SystemExit(main())
