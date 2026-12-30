from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import uuid

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.main import app


class TestRecommendationStalenessEndpoint(unittest.TestCase):
    def setUp(self) -> None:
        self.db = AsyncMock()
        self.user = SimpleNamespace(id=uuid.uuid4())

        async def override_db():
            yield self.db

        async def override_user():
            return self.user

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)

    def _request(self, *, snapshot_age_days=1, snapshot_is_latest=True):
        technology_id = uuid.uuid4()
        recommendation_snapshot_id = uuid.uuid4()
        now = datetime.now(timezone.utc)

        recommendation = SimpleNamespace(
            id=uuid.uuid4(),
            technology_id=technology_id,
            signal_snapshot_id=recommendation_snapshot_id,
            category="WATCH",
            signal_score=72.0,
            relevance_score=68.0,
            confidence=0.8,
            hype_score=10.0,
            reasoning_text="Persisted deterministic explanation.",
            scoring_config_version=1,
            recommendation_date=date.today(),
            updated_at=now,
        )
        technology = SimpleNamespace(
            id=technology_id,
            canonical_name="FastAPI",
            description="Python API framework",
            domain_tags=["backend"],
        )

        latest_snapshot = None
        if snapshot_age_days is not None:
            latest_snapshot = SimpleNamespace(
                id=(
                    recommendation_snapshot_id
                    if snapshot_is_latest
                    else uuid.uuid4()
                ),
                technology_id=technology_id,
                computed_at=now - timedelta(days=snapshot_age_days),
                window_end=now - timedelta(days=snapshot_age_days),
                formula_version="signal_v1",
            )

        recommendation_result = MagicMock()
        recommendation_result.all.return_value = [(recommendation, technology)]
        snapshots_result = MagicMock()
        snapshots_result.scalars.return_value.all.return_value = (
            [latest_snapshot] if latest_snapshot is not None else []
        )
        self.db.scalar = AsyncMock(return_value=date.today())
        self.db.execute = AsyncMock(
            side_effect=[recommendation_result, snapshots_result]
        )

        response = self.client.get("/recommendations/")
        self.assertEqual(response.status_code, 200, response.text)
        recommendation_statement = self.db.execute.await_args_list[0].args[0]
        sql = str(recommendation_statement.compile()).lower()
        self.assertIn("user_skills", sql)
        self.assertIn("not in", sql)
        return response.json()[0]

    def test_recent_recommendation_using_latest_snapshot_is_not_stale(self):
        data = self._request(snapshot_age_days=1, snapshot_is_latest=True)
        self.assertFalse(data["stale"])

    def test_newer_snapshot_marks_saved_recommendation_stale(self):
        data = self._request(snapshot_age_days=0, snapshot_is_latest=False)
        self.assertTrue(data["stale"])

    def test_snapshot_older_than_freshness_window_is_stale(self):
        data = self._request(snapshot_age_days=8, snapshot_is_latest=True)
        self.assertTrue(data["stale"])

    def test_missing_snapshot_is_stale(self):
        data = self._request(snapshot_age_days=None)
        self.assertTrue(data["stale"])


if __name__ == "__main__":
    unittest.main()
