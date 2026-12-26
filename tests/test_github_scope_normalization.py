import json
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.dialects import postgresql

from app.services.github_normalization import (
    load_github_scope_technology_map,
    normalize_github_event,
    normalize_github_scoped_events,
)


NOW = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)


def _source_event(native_id, payload, fetched_at=NOW):
    event = MagicMock()
    event.id = uuid.uuid4()
    event.source_native_id = native_id
    event.raw_payload = payload
    event.fetched_at = fetched_at
    return event


def _inventory():
    return {
        "schema_version": 1,
        "approval_status": "approved",
        "owner_review_required": False,
        "technologies": [
            {
                "technology_slug": "python",
                "repositories": [{"owner": "python", "name": "cpython"}],
                "topic": "python",
            },
            {
                "technology_slug": "fastapi",
                "repositories": [{"owner": "fastapi", "name": "fastapi"}],
                "topic": None,
            },
        ],
    }


class TestGitHubScopeInventory(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "github_scopes.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    def write(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8")

    def test_maps_repository_and_topic_scopes_to_technology_slugs(self):
        self.write(_inventory())
        mapping = load_github_scope_technology_map(self.path)
        self.assertEqual(
            mapping,
            {
                "repo:python/cpython": "python",
                "topic:python": "python",
                "repo:fastapi/fastapi": "fastapi",
            },
        )

    def test_unapproved_inventory_is_rejected(self):
        value = _inventory()
        value["approval_status"] = "draft"
        value["owner_review_required"] = True
        self.write(value)
        with self.assertRaisesRegex(RuntimeError, "owner-approved"):
            load_github_scope_technology_map(self.path)

    def test_scope_cannot_map_to_multiple_technologies(self):
        value = _inventory()
        value["technologies"][1]["repositories"] = [
            {"owner": "python", "name": "cpython"}
        ]
        self.write(value)
        with self.assertRaisesRegex(ValueError, "multiple technologies"):
            load_github_scope_technology_map(self.path)


class TestGitHubEventNormalization(unittest.TestCase):
    def setUp(self):
        self.technology_id = uuid.uuid4()

    def test_repository_snapshot_uses_repository_metadata(self):
        event = _source_event(
            "snapshot:12:2026-11-25",
            {
                "full_name": "python/cpython",
                "description": "The Python programming language",
                "stargazers_count": 100,
                "forks_count": 20,
                "updated_at": "2026-11-24T10:00:00Z",
                "html_url": "https://github.com/python/cpython",
            },
        )
        normalized = normalize_github_event(event, self.technology_id, "Python")
        self.assertIsNotNone(normalized)
        self.assertEqual(normalized.resolved_technology_id, self.technology_id)
        self.assertEqual(normalized.technology_mention_text, "Python")
        self.assertEqual(normalized.event_type, "repository_snapshot")
        self.assertIn("python/cpython", normalized.summary_text)
        self.assertIn("100 stars", normalized.summary_text)
        self.assertEqual(
            normalized.occurred_at,
            datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            normalized.source_url,
            "https://github.com/python/cpython",
        )

    def test_release_uses_published_timestamp_and_release_url(self):
        event = _source_event(
            "release:44",
            {
                "name": "Python 3.15.0",
                "tag_name": "v3.15.0",
                "published_at": "2026-11-24T09:00:00Z",
                "body": "Release notes",
                "html_url": "https://github.com/python/cpython/releases/44",
            },
        )
        normalized = normalize_github_event(event, self.technology_id, "Python")
        self.assertIsNotNone(normalized)
        self.assertEqual(normalized.event_type, "release_announcement")
        self.assertIn("Python 3.15.0", normalized.summary_text)
        self.assertIn("Release notes", normalized.summary_text)
        self.assertEqual(
            normalized.occurred_at,
            datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc),
        )

    def test_topic_snapshot_uses_fetch_time_and_topic_url(self):
        event = _source_event(
            "topic:python:2026-11-25",
            {"topic": "python", "total_count": 12345},
        )
        normalized = normalize_github_event(event, self.technology_id, "Python")
        self.assertIsNotNone(normalized)
        self.assertEqual(normalized.event_type, "topic_repository_count")
        self.assertIn("12345 repositories", normalized.summary_text)
        self.assertEqual(normalized.occurred_at, NOW)
        self.assertEqual(
            normalized.source_url,
            "https://github.com/topics/python",
        )

    def test_invalid_or_unknown_payloads_are_skipped(self):
        invalid = [
            _source_event("snapshot:1:2026-11-25", {"id": 1}),
            _source_event("release:2", {"id": 2}),
            _source_event("topic:python:2026-11-25", {"topic": "python", "total_count": True}),
            _source_event("unknown:3", {"title": "unrecognized"}),
        ]
        for event in invalid:
            with self.subTest(native_id=event.source_native_id):
                self.assertIsNone(
                    normalize_github_event(event, self.technology_id, "Python")
                )


class TestGitHubScopedNormalization(unittest.IsolatedAsyncioTestCase):
    async def test_earliest_discovery_scope_wins_and_existing_rows_are_untouched(self):
        mock_db = AsyncMock()
        technology_id = uuid.uuid4()
        source_event = _source_event(
            "release:44",
            {
                "name": "FastAPI 1.0",
                "published_at": "2026-11-24T09:00:00Z",
                "html_url": "https://github.com/fastapi/fastapi/releases/44",
            },
        )

        technology_result = MagicMock()
        technology_result.all.return_value = [(technology_id, "fastapi", "FastAPI")]
        selection_result = MagicMock()
        selection_result.all.return_value = [
            (source_event, "repo:fastapi/fastapi"),
            (source_event, "repo:python/cpython"),
        ]
        insert_result = MagicMock()
        insert_result.rowcount = 1
        mock_db.execute.side_effect = [
            technology_result,
            selection_result,
            insert_result,
        ]

        with tempfile.TemporaryDirectory() as directory:
            inventory_path = Path(directory) / "github_scopes.json"
            inventory_path.write_text(
                json.dumps(_inventory()),
                encoding="utf-8",
            )
            inserted = await normalize_github_scoped_events(
                mock_db,
                inventory_path=inventory_path,
            )

        self.assertEqual(inserted, 1)
        self.assertEqual(mock_db.execute.await_count, 3)
        mock_db.commit.assert_awaited_once()

        selection = mock_db.execute.await_args_list[1].args[0]
        sql = str(selection.compile(dialect=postgresql.dialect())).lower()
        self.assertIn("join source_event_scopes", sql)
        self.assertIn("join sources", sql)
        self.assertIn("left outer join normalized_events", sql)
        self.assertIn("source_event_scopes.recorded_at asc", sql)
        self.assertIn("source_event_scopes.scope_key asc", sql)
        self.assertIn("github", selection.compile(dialect=postgresql.dialect()).params.values())

        insert = mock_db.execute.await_args_list[2].args[0]
        compiled = insert.compile(dialect=postgresql.dialect())
        self.assertIn(
            "on conflict (source_event_id) do nothing",
            str(compiled).lower(),
        )
        self.assertIn(source_event.id, compiled.params.values())
        self.assertIn(technology_id, compiled.params.values())
        self.assertIn("release_announcement", compiled.params.values())
        self.assertIn("FastAPI", compiled.params.values())

    async def test_no_pending_scoped_github_events_does_not_commit(self):
        mock_db = AsyncMock()
        technology_result = MagicMock()
        technology_result.all.return_value = [(uuid.uuid4(), "python", "Python")]
        selection_result = MagicMock()
        selection_result.all.return_value = []
        mock_db.execute.side_effect = [technology_result, selection_result]

        with tempfile.TemporaryDirectory() as directory:
            inventory_path = Path(directory) / "github_scopes.json"
            inventory_path.write_text(
                json.dumps(_inventory()),
                encoding="utf-8",
            )
            inserted = await normalize_github_scoped_events(
                mock_db,
                inventory_path=inventory_path,
            )

        self.assertEqual(inserted, 0)
        self.assertEqual(mock_db.execute.await_count, 2)
        mock_db.commit.assert_not_awaited()

    async def test_large_pending_set_uses_bounded_insert_batches(self):
        mock_db = AsyncMock()
        technology_id = uuid.uuid4()
        events = [
            _source_event(
                f"release:{index}",
                {
                    "name": f"Release {index}",
                    "published_at": "2026-11-24T09:00:00Z",
                },
            )
            for index in range(3)
        ]
        technology_result = MagicMock()
        technology_result.all.return_value = [(technology_id, "python", "Python")]
        selection_result = MagicMock()
        selection_result.all.return_value = [
            (event, "repo:python/cpython") for event in events
        ]
        first_insert = MagicMock()
        first_insert.rowcount = 2
        second_insert = MagicMock()
        second_insert.rowcount = 1
        mock_db.execute.side_effect = [
            technology_result,
            selection_result,
            first_insert,
            second_insert,
        ]

        with tempfile.TemporaryDirectory() as directory:
            inventory_path = Path(directory) / "github_scopes.json"
            inventory_path.write_text(
                json.dumps(_inventory()),
                encoding="utf-8",
            )
            with patch(
                "app.services.github_normalization.NORMALIZATION_INSERT_BATCH_SIZE",
                2,
            ):
                inserted = await normalize_github_scoped_events(
                    mock_db,
                    inventory_path=inventory_path,
                )

        self.assertEqual(inserted, 3)
        self.assertEqual(mock_db.execute.await_count, 4)
        mock_db.commit.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
