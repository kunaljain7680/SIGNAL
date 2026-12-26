import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.workers.recommendation_job_runner import requeue_recommendation_job_after_profile_change


NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)


class TestRecommendationJobRequeue(unittest.TestCase):
    def make_job(self, status, started_at=None):
        return SimpleNamespace(
            status=status,
            current_step="DONE",
            retry_count=2,
            next_retry_at=NOW + timedelta(minutes=1),
            reasoning_payload={"old": "reasoning"},
            error_message="previous error",
            started_at=started_at,
            completed_at=NOW,
            updated_at=NOW - timedelta(minutes=1),
        )

    def test_completed_job_is_reset_after_profile_change(self):
        job = self.make_job("COMPLETED")
        self.assertTrue(requeue_recommendation_job_after_profile_change(job, now=NOW))
        self.assertEqual(job.status, "PENDING")
        self.assertEqual(job.current_step, "INIT")
        self.assertEqual(job.retry_count, 0)
        self.assertIsNone(job.next_retry_at)
        self.assertEqual(job.reasoning_payload, {})
        self.assertIsNone(job.error_message)
        self.assertIsNone(job.started_at)
        self.assertIsNone(job.completed_at)

    def test_recent_running_job_requests_one_refresh_after_current_run(self):
        job = self.make_job("RUNNING", NOW - timedelta(minutes=2))
        self.assertFalse(requeue_recommendation_job_after_profile_change(job, now=NOW))
        self.assertEqual(job.status, "RUNNING")
        self.assertTrue(job.reasoning_payload["rerun_requested"])

    def test_stale_running_job_is_requeued(self):
        job = self.make_job("RUNNING", NOW - timedelta(minutes=31))
        self.assertTrue(requeue_recommendation_job_after_profile_change(job, now=NOW))
        self.assertEqual(job.status, "PENDING")
        self.assertIsNone(job.started_at)

    def test_naive_clock_is_rejected(self):
        job = self.make_job("COMPLETED")
        with self.assertRaises(ValueError):
            requeue_recommendation_job_after_profile_change(job, now=datetime(2026, 12, 27, 12))


if __name__ == "__main__":
    unittest.main()
