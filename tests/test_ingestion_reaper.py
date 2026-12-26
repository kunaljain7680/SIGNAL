import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.workers.scheduler import reap_stale_ingestion_runs


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


class AsyncContext:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc, tb):
        return False


class TestStaleIngestionRunReaper(unittest.IsolatedAsyncioTestCase):
    async def test_stale_runs_are_failed_and_source_health_is_recomputed(self):
        source_id = "source-1"
        run = SimpleNamespace(
            source_id=source_id,
            status="FETCHING",
            current_step="FETCHING",
            started_at=NOW - timedelta(minutes=25),
            completed_at=None,
            next_retry_at=None,
            error_message=None,
        )
        source = SimpleNamespace(health_status="healthy")

        session = AsyncMock()
        session.begin.return_value = AsyncContext(None)
        session.scalars = AsyncMock(side_effect=[[run], ["FAILED", "COMPLETED"]])
        session.get = AsyncMock(return_value=source)
        factory = MagicMock(return_value=AsyncContext(session))

        count = await reap_stale_ingestion_runs(session_factory=factory, now=NOW)

        self.assertEqual(count, 1)
        self.assertEqual(run.status, "FAILED")
        self.assertEqual(run.current_step, "FAILED")
        self.assertEqual(run.completed_at, NOW)
        self.assertIsNone(run.next_retry_at)
        self.assertIn("stale-run reaper", run.error_message)
        self.assertEqual(source.health_status, "degraded")
        self.assertEqual(session.scalars.await_count, 2)

    async def test_no_stale_runs_leaves_health_unchanged(self):
        session = AsyncMock()
        session.begin.return_value = AsyncContext(None)
        session.scalars = AsyncMock(return_value=[])
        factory = MagicMock(return_value=AsyncContext(session))

        count = await reap_stale_ingestion_runs(session_factory=factory, now=NOW)

        self.assertEqual(count, 0)
        session.get.assert_not_awaited()
        session.scalars.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
