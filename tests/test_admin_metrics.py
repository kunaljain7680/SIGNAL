import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.api.endpoints.admin import get_operational_metrics


class TestOperationalMetrics(unittest.IsolatedAsyncioTestCase):
    async def test_returns_source_pipeline_ai_and_analysis_aggregates(self):
        source_id = uuid.uuid4()
        source = SimpleNamespace(
            id=source_id,
            name="Hacker News",
            type="hn",
            is_active=True,
            health_status="healthy",
            last_run_at=datetime.now(timezone.utc),
        )
        db = AsyncMock()

        source_result = MagicMock()
        source_result.all.return_value = [source]
        db.scalars.return_value = source_result

        event_result = MagicMock()
        event_result.all.return_value = [(source_id, 12)]
        run_result = MagicMock()
        run_result.all.return_value = [(source_id, 4, 1, 3, 2.5)]
        resolution_result = MagicMock()
        resolution_result.all.return_value = [
            ("exact_alias", 20),
            ("llm", 2),
            (None, 1),
        ]
        llm_result = MagicMock()
        llm_result.one.return_value = (3, 1, 120, 45, 0.02, 180.0)
        db.execute.side_effect = [
            event_result,
            run_result,
            resolution_result,
            llm_result,
        ]
        db.scalar.side_effect = [2, 1, 1, 2, 0, 14, 3]

        metrics = await get_operational_metrics(db)

        self.assertEqual(metrics["window_hours"], 24)
        self.assertEqual(metrics["sources"][0]["events_24h"], 12)
        self.assertEqual(metrics["sources"][0]["runs_24h"], 4)
        self.assertEqual(metrics["sources"][0]["failure_rate_24h"], 0.25)
        self.assertEqual(metrics["pipeline"]["pending_ingestion_runs"], 2)
        self.assertEqual(metrics["pipeline"]["pending_recommendation_jobs"], 1)
        self.assertEqual(metrics["pipeline"]["ingestion_run_dead_letters"], 1)
        self.assertEqual(metrics["ai"]["attempts_24h"], 3)
        self.assertEqual(metrics["ai"]["failures_24h"], 1)
        self.assertEqual(metrics["ai"]["input_tokens_24h"], 120)
        self.assertEqual(metrics["analysis"]["resolution_methods_24h"]["exact_alias"], 20)
        self.assertEqual(metrics["analysis"]["recommendation_category_changes_24h"], 3)


if __name__ == "__main__":
    unittest.main()
