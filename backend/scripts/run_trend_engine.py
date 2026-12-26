"""Recompute versioned multi-source SIGNAL snapshots from persisted evidence."""

import argparse
import asyncio
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import AsyncSessionLocal
from app.services.trend_engine import compute_signal_snapshots


async def _run() -> int:
    async with AsyncSessionLocal() as db:
        summary = await compute_signal_snapshots(db)
    print(
        "Trend calculation: "
        f"technologies={summary.technologies_examined} "
        f"inserted={summary.snapshots_inserted} "
        f"already_present={summary.snapshots_already_present} "
        f"sources_reporting={summary.sources_reporting} "
        f"window={summary.window_start.isoformat()}..{summary.window_end.isoformat()}"
    )
    return 0


def main() -> int:
    argparse.ArgumentParser(
        description="Compute deterministic multi-source signal snapshots."
    ).parse_args()
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
