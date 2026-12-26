import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.services.candidate_classification import classify_unresolved_mentions


class FakeLLM:
    async def classify(self, mention, context):
        return SimpleNamespace(
            configured=True,
            classification=SimpleNamespace(
                is_known_alias=True,
                is_new_technology=False,
                is_noise=False,
                suggested_canonical_name="PostgreSQL",
                confidence=0.94,
                reasoning="The mention is a common alias.",
            ),
            provider="gemini",
            model="gemini-3.8-flash",
            input_tokens=80,
            output_tokens=24,
            attempts=(
                SimpleNamespace(
                    provider="gemini",
                    model="gemini-3.8-flash",
                    latency_ms=120,
                    success=True,
                    input_tokens=80,
                    output_tokens=24,
                    error_type=None,
                ),
            ),
        )


class TestCandidateClassification(unittest.IsolatedAsyncioTestCase):
    async def test_classified_mentions_create_review_candidates_without_approval(self):
        db = AsyncMock()
        event = MagicMock()
        event.id = uuid.uuid4()
        event.technology_mention_text = "postgres"
        event.summary_text = "Postgres used in a backend job."
        pending_result = MagicMock()
        pending_result.__iter__.return_value = iter([event])
        db.scalars.return_value = pending_result
        db.scalar.return_value = uuid.uuid4()

        summary = await classify_unresolved_mentions(
            db,
            llm_client=FakeLLM(),
        )

        self.assertEqual(summary.events_examined, 1)
        self.assertEqual(summary.mentions_classified, 1)
        self.assertEqual(summary.provider_failures, 0)
        self.assertEqual(summary.skipped_no_provider, 0)
        db.commit.assert_awaited_once()

        candidate_insert = next(
            call.args[0]
            for call in db.scalar.await_args_list
            if call.args
        ) if db.scalar.await_args_list else None
        self.assertIsNotNone(candidate_insert)
        sql = str(candidate_insert.compile()).lower()
        self.assertIn("technology_candidates", sql)
        self.assertIn("do update", sql)
        self.assertIn("pending", candidate_insert.compile().params.values())

    async def test_no_configured_provider_leaves_rows_retryable(self):
        db = AsyncMock()
        event = MagicMock()
        event.id = uuid.uuid4()
        event.technology_mention_text = "UncataloguedThing"
        event.summary_text = "A description."
        pending_result = MagicMock()
        pending_result.__iter__.return_value = iter([event])
        db.scalars.return_value = pending_result
        llm = MagicMock()
        llm.classify = AsyncMock(
            return_value=SimpleNamespace(
                classification=None,
                provider=None,
                model=None,
                input_tokens=None,
                output_tokens=None,
                attempts=(),
                configured=False,
            )
        )

        summary = await classify_unresolved_mentions(db, llm_client=llm)

        self.assertEqual(summary.skipped_no_provider, 1)
        self.assertEqual(summary.mentions_classified, 0)
        db.execute.assert_not_awaited()
        db.commit.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
