"""Generate deterministic persisted recommendations for active SIGNAL users."""

import asyncio
from dataclasses import asdict

from app.workers.recommendation_worker import run_recommendations_for_active_users


async def _run() -> int:
    summary = await run_recommendations_for_active_users()
    print(asdict(summary))
    return 0 if summary.users_failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
