import asyncio
import unittest
import uuid
from unittest.mock import patch

from app.workers.recommendation_job_runner import RecommendationJobResult
from app.workers.recommendation_worker import run_recommendations_for_active_users


class FakeSession:
    def __init__(self, users):
        self.users = users

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def scalars(self, statement):
        return self.users

    async def execute(self, statement):
        return type("Result", (), {"all": lambda self: []})()


class TestRecommendationFanout(unittest.IsolatedAsyncioTestCase):
    async def test_users_are_processed_concurrently_with_a_bound(self):
        users = [uuid.uuid4() for _ in range(6)]
        active = 0
        max_active = 0

        class Factory:
            def __call__(self):
                return FakeSession(users)

        async def fake_run_job(user_id, session_factory, **kwargs):
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.01)
            active -= 1
            from datetime import date
            return RecommendationJobResult(
                user_id=user_id,
                recommendation_date=date(2026, 12, 26),
                status="COMPLETED",
                recommendations_written=2,
                category_counts={"WATCH": 2},
            )

        with patch(
            "app.workers.recommendation_worker.run_recommendation_job",
            side_effect=fake_run_job,
        ):
            summary = await run_recommendations_for_active_users(
                session_factory=Factory(),
                max_concurrency=2,
            )

        self.assertEqual(summary.users_found, 6)
        self.assertEqual(summary.users_completed, 6)
        self.assertEqual(summary.recommendations_written, 12)
        self.assertLessEqual(max_active, 2)
        self.assertGreater(max_active, 1)


if __name__ == "__main__":
    unittest.main()
