import asyncio
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.workers.scheduler import run_due_sources_once


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


class TestSchedulerFanout(unittest.IsolatedAsyncioTestCase):
    async def test_due_sources_run_concurrently_within_configured_bound(self):
        active = 0
        maximum_active = 0
        completed = []

        async def fake_run(connector_name, **kwargs):
            nonlocal active, maximum_active
            active += 1
            maximum_active = max(maximum_active, active)
            await asyncio.sleep(0.02)
            completed.append(connector_name)
            active -= 1
            return SimpleNamespace(status="COMPLETED")

        async def no_reap(**kwargs):
            return 0

        async def due_sources(*args, **kwargs):
            return ["hn_algolia", "github", "remotive"]

        with (
            patch("app.workers.scheduler.reap_stale_ingestion_runs", side_effect=no_reap),
            patch("app.workers.scheduler._get_due_connector_names", side_effect=due_sources),
            patch("app.workers.scheduler.run_source_once", side_effect=fake_run),
        ):
            await run_due_sources_once(
                session_factory=AsyncMock(),
                now_factory=lambda: NOW,
                max_concurrency=3,
            )

        self.assertEqual(maximum_active, 3)
        self.assertCountEqual(completed, ["hn_algolia", "github", "remotive"])

    async def test_source_fanout_never_exceeds_configured_limit(self):
        active = 0
        maximum_active = 0

        async def fake_run(connector_name, **kwargs):
            nonlocal active, maximum_active
            active += 1
            maximum_active = max(maximum_active, active)
            await asyncio.sleep(0.01)
            active -= 1
            return SimpleNamespace(status="COMPLETED")

        async def no_reap(**kwargs):
            return 0

        async def due_sources(*args, **kwargs):
            return ["hn_algolia", "github", "remotive"]

        with (
            patch("app.workers.scheduler.reap_stale_ingestion_runs", side_effect=no_reap),
            patch("app.workers.scheduler._get_due_connector_names", side_effect=due_sources),
            patch("app.workers.scheduler.run_source_once", side_effect=fake_run),
        ):
            await run_due_sources_once(
                session_factory=AsyncMock(),
                now_factory=lambda: NOW,
                max_concurrency=2,
            )

        self.assertEqual(maximum_active, 2)

    async def test_non_positive_concurrency_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "positive"):
            await run_due_sources_once(
                session_factory=AsyncMock(),
                now_factory=lambda: NOW,
                max_concurrency=0,
            )


if __name__ == "__main__":
    unittest.main()
