import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql

from app.services.candidate_review import (
    _slugify,
    review_technology_candidate,
)


NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)


class TestCandidateReviewHelpers(unittest.TestCase):
    def test_slugify_is_stable(self):
        self.assertEqual(_slugify("Lang Graph 2"), "lang-graph-2")


class TestCandidateReview(unittest.IsolatedAsyncioTestCase):
    async def test_reject_marks_candidate_and_unresolved_rows(self):
        db = AsyncMock()
        candidate = SimpleNamespace(
            id=uuid.uuid4(),
            status="pending",
            confidence=0.71,
            mention_key="unknown framework",
            reviewed_at=None,
        )
        db.scalar.return_value = candidate
        update_result = MagicMock()
        update_result.rowcount = 3
        db.execute.return_value = update_result

        result = await review_technology_candidate(
            db,
            candidate.id,
            action="reject",
            now_factory=lambda: NOW,
        )

        self.assertEqual(result.status, "rejected")
        self.assertEqual(result.resolved_event_count, 3)
        db.commit.assert_awaited_once()
        statement = db.execute.await_args.args[0]
        compiled = statement.compile(dialect=postgresql.dialect())
        self.assertIn("manual_reject", compiled.params.values())

    async def test_approve_alias_resolves_matching_events_without_creating_technology(self):
        db = AsyncMock()
        candidate_id = uuid.uuid4()
        technology_id = uuid.uuid4()
        candidate = SimpleNamespace(
            id=candidate_id,
            status="pending",
            confidence=0.94,
            mention_text="Postgres",
            mention_key="postgres",
            matched_technology_id=technology_id,
            reviewed_at=None,
            updated_at=NOW,
        )
        technology = SimpleNamespace(id=technology_id, status="active")
        db.scalar.side_effect = [candidate, technology]
        alias_result = MagicMock()
        alias_result.rowcount = 0
        resolve_result = MagicMock()
        resolve_result.rowcount = 4
        db.execute.side_effect = [alias_result, resolve_result]

        result = await review_technology_candidate(
            db,
            candidate_id,
            action="approve_alias",
            now_factory=lambda: NOW,
        )

        self.assertEqual(result.status, "approved")
        self.assertEqual(result.technology_id, technology_id)
        self.assertEqual(result.resolved_event_count, 4)
        db.add.assert_not_called()
        db.commit.assert_awaited_once()
        resolve_statement = db.execute.await_args_list[1].args[0]
        compiled = resolve_statement.compile(dialect=postgresql.dialect())
        self.assertIn("manual_review", compiled.params.values())
        self.assertIn(technology_id, compiled.params.values())


if __name__ == "__main__":
    unittest.main()
