"""Recompute domain affinity from unprocessed SIGNAL telemetry events."""

import argparse
import asyncio
from dataclasses import asdict
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import AsyncSessionLocal
from app.services.user_affinity import recompute_pending_user_affinity


async def _run(batch_size: int) -> int:
    async with AsyncSessionLocal() as db:
        summary = await recompute_pending_user_affinity(db, batch_size=batch_size)
    print(asdict(summary))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Recompute per-user domain affinity from pending telemetry."
    )
    parser.add_argument("--batch-size", type=int, default=1_000)
    args = parser.parse_args()
    if args.batch_size < 1:
        raise SystemExit("--batch-size must be positive.")
    return asyncio.run(_run(args.batch_size))


if __name__ == "__main__":
    raise SystemExit(main())
