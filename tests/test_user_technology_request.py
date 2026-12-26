import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql

from app.services.candidate_classification import create_user_technology_candidate


NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)


class FakeTechnologyClassifier:
    async def classify(self, mention, context):
        return SimpleNamespace(
            configured=True,
            classification=SimpleNamespace(
                is_known_alias=False,
                is_new_technology=True,
                is_noise=False,
                suggested_canonical_name="C++",
                confidence=0.96,
                reasoning="A recognized programming language.",
            ),
            attempts=(
                SimpleNamespace(
                    provider="gemini",
                    model="gemini-3.8-flash",
                    input_tokens=80,
                    output_tokens=24,
                    latency_ms=120,
                    success=True,
                    error_type=None,
                ),
            ),
        )


class TestUserTechnologyRequest(unittest.IsolatedAsyncioTestCase):
    async def test_new_technology_request_is_classified_and_queued_for_review(self):
        db = MagicMock()
        db.scalar = AsyncMock()
        db.get = AsyncMock()
        db.commit = AsyncMock()
        db.add = MagicMock()
        candidate_id = uuid.uuid4()
        candidate = SimpleNamespace(id=candidate_id, status="pending")
        db.scalar.side_effect = [None, candidate_id]
        db.get.return_value = candidate

        result = await create_user_technology_candidate(
            db,
            "  C++  ",
            "Requested from Explore",
            llm_client=FakeTechnologyClassifier(),
            now_factory=lambda: NOW,
        )

        self.assertEqual(result.candidate.id, candidate_id)
        self.assertEqual(result.candidate.status, "pending")
        self.assertTrue(result.ai_configured)
        self.assertTrue(result.classification_succeeded)
        self.assertFalse(result.already_submitted)
        db.commit.assert_awaited_once()

        insert_statement = db.scalar.await_args_list[-1].args[0]
        compiled = insert_statement.compile(dialect=postgresql.dialect())
        self.assertIn("technology_candidates", str(compiled).lower())
        self.assertIn("pending", compiled.params.values())
        self.assertIn("C++", compiled.params.values())

    async def test_missing_ai_provider_saves_unclassified_request_for_manual_review(self):
        db = MagicMock()
        db.scalar = AsyncMock()
        db.get = AsyncMock()
        db.commit = AsyncMock()
        db.add = MagicMock()
        candidate_id = uuid.uuid4()
        candidate = SimpleNamespace(
            id=candidate_id,
            status="pending",
            confidence=0.0,
            reasoning="Unclassified user request: optional AI classification is unavailable.",
            is_new_technology=True,
        )
        db.scalar.side_effect = [None, candidate_id]
        db.get.return_value = candidate
        classifier = SimpleNamespace(
            classify=AsyncMock(
                return_value=SimpleNamespace(
                    configured=False,
                    classification=None,
                    attempts=(),
                )
            )
        )

        result = await create_user_technology_candidate(
            db,
            "C++",
            llm_client=classifier,
            now_factory=lambda: NOW,
        )

        self.assertEqual(result.candidate.id, candidate_id)
        self.assertEqual(result.candidate.status, "pending")
        self.assertFalse(result.ai_configured)
        self.assertFalse(result.classification_succeeded)
        db.commit.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
