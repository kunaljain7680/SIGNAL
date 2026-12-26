from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.main import app


class TestTelemetryEndpoint(unittest.TestCase):
    def setUp(self):
        self.user = SimpleNamespace(id=uuid.uuid4(), email="demo@example.com")
        self.technology_id = uuid.uuid4()
        self.mock_db = MagicMock()
        self.mock_db.scalar = AsyncMock()
        self.mock_db.execute = AsyncMock()
        self.mock_db.commit = AsyncMock()
        self.mock_db.refresh = AsyncMock()
        self.mock_db.add = MagicMock()

        async def override_db():
            yield self.mock_db

        async def override_user():
            return self.user

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)

    def test_completed_learning_marks_skill_mastered(self):
        technology = SimpleNamespace(
            id=self.technology_id,
            status="active",
            canonical_name="FastAPI",
        )
        self.mock_db.scalar.return_value = technology
        added_events = []
        self.mock_db.add.side_effect = added_events.append

        async def refresh(event):
            event.id = uuid.uuid4()
            event.occurred_at = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

        self.mock_db.refresh.side_effect = refresh
        self.mock_db.scalar.return_value = technology

        response = self.client.post(
            "/me/telemetry",
            json={
                "technology_id": str(self.technology_id),
                "event_type": "completed_learning",
            },
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["event_type"], "completed_learning")
        self.assertEqual(len(added_events), 1)
        self.assertEqual(added_events[0].event_type, "completed_learning")
        self.mock_db.execute.assert_awaited_once()

        statement = self.mock_db.execute.await_args.args[0]
        compiled = statement.compile(dialect=postgresql.dialect())
        self.assertIn("mastered", compiled.params.values())
        self.assertIn(self.user.id, compiled.params.values())
        self.assertIn(self.technology_id, compiled.params.values())
        self.mock_db.commit.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
