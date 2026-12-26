import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.remotive_normalization import normalize_remotive_event


class TestRemotiveNormalization(unittest.TestCase):
    def make_event(self, payload):
        return SimpleNamespace(
            id=uuid.uuid4(),
            raw_payload=payload,
            fetched_at=datetime(2026, 11, 25, 12, tzinfo=timezone.utc),
        )

    def test_job_uses_primary_tag_without_republishing_description(self):
        event = self.make_event(
            {
                "title": "Backend Engineer",
                "company_name": "Example Systems",
                "publication_date": "2026-11-24T08:00:00",
                "url": "https://remotive.com/jobs/1",
                "tags": ["Python", "PostgreSQL"],
                "description": "<p>Private provider description</p>",
            }
        )
        normalized = normalize_remotive_event(event)
        self.assertEqual(normalized.technology_mention_text, "Python")
        self.assertIsNone(normalized.resolved_technology_id)
        self.assertIsNone(normalized.resolution_confidence)
        self.assertEqual(normalized.event_type, "job_posting")
        self.assertEqual(normalized.summary_text, "Backend Engineer at Example Systems")
        self.assertNotIn("Private provider description", normalized.summary_text)
        self.assertEqual(
            normalized.occurred_at,
            datetime(2026, 11, 24, 8, tzinfo=timezone.utc),
        )
        self.assertEqual(normalized.source_url, "https://remotive.com/jobs/1")

    def test_missing_tags_falls_back_to_title_for_review(self):
        normalized = normalize_remotive_event(
            self.make_event({"title": "AI platform developer"})
        )
        self.assertEqual(
            normalized.technology_mention_text,
            "AI platform developer",
        )

    def test_invalid_title_is_skipped(self):
        self.assertIsNone(normalize_remotive_event(self.make_event({"tags": ["Python"]})))


if __name__ == "__main__":
    unittest.main()
