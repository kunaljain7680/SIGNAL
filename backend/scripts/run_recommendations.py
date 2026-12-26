"""Generate deterministic persisted recommendations for active SIGNAL users."""

import argparse
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.user import User
from app.services.recommendation_engine import generate_user_recommendations


async def _run(batch_size: int) -> int:
    async with AsyncSessionLocal() as db:
        user_ids = list(
            await db.scalars(
                select(User.id).where(User.is_active.is_(True)).order_by(User.created_at)
            )
        )

    total = 0
    for user_id in user_ids:
        async with AsyncSessionLocal() as db:
            summary = await generate_user_recommendations(db, user_id)
        total += summary.recommendations_written
        print(
            f"user_id={summary.user_id} date={summary.recommendation_date} "
            f"written={summary.recommendations_written} "
            f"categories={summary.category_counts} "
            f"mastered_skipped={summary.mastered_skipped} "
            f"without_signal_skipped={summary.without_signal_skipped}"
        )
    print(f"users_processed={len(user_ids)} recommendations_written={total}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Persist today's deterministic SIGNAL recommendations."
    )
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()
    if args.batch_size < 1:
        raise SystemExit("--batch-size must be positive.")
    return asyncio.run(_run(args.batch_size))


if __name__ == "__main__":
    raise SystemExit(main())
