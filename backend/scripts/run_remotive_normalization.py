"""Normalize pending Remotive jobs while retaining source provenance."""

import asyncio
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import AsyncSessionLocal
from app.services.remotive_normalization import normalize_remotive_events


async def main() -> None:
    async with AsyncSessionLocal() as db:
        inserted = await normalize_remotive_events(db)
    print(
        "Completed Remotive normalization: "
        f"normalized_inserted={inserted}"
    )


if __name__ == "__main__":
    asyncio.run(main())
