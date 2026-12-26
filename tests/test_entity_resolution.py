import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql

from app.services.entity_resolution import (
    choose_fuzzy_match,
    normalize_mention_key,
    resolve_pending_events,
)


class TestResolutionHelpers(unittest.TestCase):
    def test_mention_key_normalizes_case_and_whitespace(self):
        self.assertEqual(
            normalize_mention_key("  LangGraph   "),
            "langgraph",
        )

    def test_fuzzy_match_requires_a_clear_winner(self):
        best = uuid.uuid4()
        second = uuid.uuid4()
        self.assertEqual(
            choose_fuzzy_match([(best, 0.91), (second, 0.70)]),
            (best, 0.91),
        )
        self.assertIsNone(
            choose_fuzzy_match([(best, 0.91), (second, 0.87)])
        )
        self.assertIsNone(choose_fuzzy_match([(best, 0.49)]))


class TestPendingEntityResolution(unittest.IsolatedAsyncioTestCase):
    async def test_exact_alias_match_updates_resolution_metadata(self):
        db = AsyncMock()
        event = MagicMock()
        event.id = uuid.uuid4()
        event.technology_mention_text = "Postgres"
        pending_result = MagicMock()
        pending_result.__iter__.return_value = iter([event])
        exact_result = MagicMock()
        exact_result.all.return_value = [uuid.uuid4()]
        db.scalars.side_effect = [pending_result, exact_result]

        summary = await resolve_pending_events(db)

        self.assertEqual(summary.examined, 1)
        self.assertEqual(summary.exact_matches, 1)
        self.assertEqual(summary.fuzzy_matches, 0)
        self.assertEqual(summary.unresolved, 0)
        db.commit.assert_awaited_once()
        update_stmt = db.execute.await_args.args[0]
        compiled = update_stmt.compile(dialect=postgresql.dialect())
        params = compiled.params.values()
        self.assertIn("exact_alias", params)
        self.assertIn(1.0, params)

    async def test_ambiguous_fuzzy_match_remains_unresolved(self):
        db = AsyncMock()
        event = MagicMock()
        event.id = uuid.uuid4()
        event.technology_mention_text = "LangChian"
        pending_result = MagicMock()
        pending_result.__iter__.return_value = iter([event])
        exact_result = MagicMock()
        exact_result.all.return_value = []
        fuzzy_result = MagicMock()
        fuzzy_result.all.return_value = [
            (uuid.uuid4(), 0.82),
            (uuid.uuid4(), 0.78),
        ]
        db.scalars.side_effect = [pending_result, exact_result]
        db.execute.return_value = fuzzy_result

        summary = await resolve_pending_events(db)

        self.assertEqual(summary.examined, 1)
        self.assertEqual(summary.unresolved, 1)
        db.commit.assert_not_awaited()
        statement = db.execute.await_args.args[0]
        sql = str(statement.compile(dialect=postgresql.dialect())).lower()
        self.assertIn("similarity", sql)
        self.assertIn("technology_aliases", sql)


if __name__ == "__main__":
    unittest.main()
