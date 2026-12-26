import unittest
import uuid
from datetime import date

from app.workers.recommendation_job_runner import recommendation_job_idempotency_key


class TestRecommendationJobIdempotency(unittest.TestCase):
    def test_same_user_and_date_share_the_same_key(self):
        user_id = uuid.uuid4()
        expected = f"rec_{user_id}_2026-12-26"
        self.assertEqual(
            recommendation_job_idempotency_key(
                user_id,
                date(2026, 12, 26),
            ),
            expected,
        )


if __name__ == "__main__":
    unittest.main()
