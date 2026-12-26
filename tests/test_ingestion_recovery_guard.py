import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from app.ingestion.contracts import AuthConfig, FetchResult, RateLimitConfig
from app.workers.run_once import run_source_once
from tests.test_ingestion_runner import _FakeStore


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


class RecoveryTestConnector:
    name = "github"
    auth = AuthConfig(required_env=())
    rate_limit = RateLimitConfig(
        min_run_interval_s=24 * 60 * 60,
        min_request_interval_s=0,
    )

    async def scopes(self):
        return ["repo:python/cpython"]

    async def fetch_since(self, scope_key, cursor):
        return FetchResult([], {"checked": True})


class TestIngestionRecoveryGuard(unittest.IsolatedAsyncioTestCase):
    async def test_normal_source_run_respects_minimum_interval(self):
        store = _FakeStore(source_name="GitHub", source_type="github")
        store.source.last_run_at = NOW

        outcome = await run_source_once(
            "github",
            session_factory=store.factory,
            env={},
            now_factory=lambda: NOW,
            connector=RecoveryTestConnector(),
            source_identity=("GitHub", "github"),
        )

        self.assertEqual(outcome.status, "SKIPPED")
        self.assertIsNone(outcome.run_id)
        self.assertEqual(store.runs, {})

    async def test_admin_recovery_bypasses_schedule_for_github(self):
        store = _FakeStore(source_name="GitHub", source_type="github")
        store.source.last_run_at = NOW

        outcome = await run_source_once(
            "github",
            session_factory=store.factory,
            env={},
            now_factory=lambda: NOW,
            connector=RecoveryTestConnector(),
            source_identity=("GitHub", "github"),
            recovery_attempt=True,
        )

        self.assertEqual(outcome.status, "COMPLETED")
        self.assertIsNotNone(outcome.run_id)
        self.assertEqual(store.runs[outcome.run_id].status, "COMPLETED")
        self.assertEqual(
            store.source.cursor_state,
            {"repo:python/cpython": {"checked": True}},
        )

    async def test_remotive_recovery_keeps_six_hour_success_guard(self):
        store = _FakeStore(source_name="Remotive", source_type="jobs")
        store.source.cursor_state = {
            "feed": {"last_fetched_at": NOW.isoformat()}
        }

        class RemotiveTestConnector(RecoveryTestConnector):
            name = "remotive"
            rate_limit = RateLimitConfig(
                min_run_interval_s=6 * 60 * 60,
                min_request_interval_s=0,
            )

            async def scopes(self):
                return ["feed"]

        outcome = await run_source_once(
            "remotive",
            session_factory=store.factory,
            env={},
            now_factory=lambda: NOW,
            connector=RemotiveTestConnector(),
            source_identity=("Remotive", "jobs"),
            recovery_attempt=True,
        )

        self.assertEqual(outcome.status, "SKIPPED")
        self.assertIsNone(outcome.run_id)
        self.assertEqual(store.runs, {})


if __name__ == "__main__":
    unittest.main()
