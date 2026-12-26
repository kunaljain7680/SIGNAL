import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.core.database import get_db
from app.main import app


class TestTechnologySearchEndpoint(unittest.TestCase):
    def setUp(self):
        self.db = AsyncMock()

        async def override_get_db():
            yield self.db

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.pop(get_db, None)

    def test_typo_search_returns_ranked_fuzzy_match(self):
        technology = SimpleNamespace(
            id=uuid.uuid4(),
            canonical_name="PostgreSQL",
            slug="postgresql",
            description="Relational database",
            domain_tags=["database"],
            learning_effort_hours_estimate=20,
            status="active",
            created_at=datetime(2026, 12, 27, tzinfo=timezone.utc),
        )
        result = MagicMock()
        result.all.return_value = [(technology, False, 0.84)]
        self.db.execute.return_value = result

        response = self.client.get("/technologies/search?q=postgreql")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["canonical_name"], "PostgreSQL")
        self.assertEqual(response.json()[0]["match_type"], "fuzzy")
        self.assertEqual(response.json()[0]["similarity"], 0.84)

        statement = self.db.execute.await_args.args[0]
        compiled = statement.compile(dialect=postgresql.dialect())
        sql = str(compiled).lower()
        self.assertIn("similarity", sql)
        self.assertIn("technology_aliases", sql)
        self.assertIn("0.6", str(compiled.params.values()))

    def test_exact_name_is_reported_as_exact(self):
        technology = SimpleNamespace(
            id=uuid.uuid4(),
            canonical_name="FastAPI",
            slug="fastapi",
            description=None,
            domain_tags=["backend"],
            learning_effort_hours_estimate=None,
            status="active",
            created_at=datetime(2026, 12, 27, tzinfo=timezone.utc),
        )
        result = MagicMock()
        result.all.return_value = [(technology, False, 1.0)]
        self.db.execute.return_value = result

        response = self.client.get("/technologies/search?q=FastAPI")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["match_type"], "exact_name")
        self.assertEqual(response.json()[0]["similarity"], 1.0)


if __name__ == "__main__":
    unittest.main()
