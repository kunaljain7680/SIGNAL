import asyncio
import unittest
import uuid
from pathlib import Path
import sys
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.workers.run_once import RunOutcome
from scripts.run_signal_pipeline import _ingest_registered_sources


class TestManualPipelineIngestionConcurrency(unittest.IsolatedAsyncioTestCase):
    async def test_all_sources_fan_out_with_maximum_three_and_isolated_failure(self):
        active = 0
        maximum_active = 0
        calls = []

        async def fake_run(connector_name):
            nonlocal active, maximum_active
            calls.append(connector_name)
            active += 1
            maximum_active = max(maximum_active, active)
            await asyncio.sleep(0.01)
            active -= 1
            if connector_name == "github":
                raise RuntimeError("simulated provider error")
            return RunOutcome(
                connector_name=connector_name,
                source_name=connector_name,
                status="COMPLETED",
                run_id=uuid.uuid4(),
            )

        with patch(
            "scripts.run_signal_pipeline.run_source_once",
            side_effect=fake_run,
        ):
            result = await _ingest_registered_sources(max_concurrency=3)

        self.assertEqual(set(calls), {"hn_algolia", "github", "remotive"})
        self.assertEqual(maximum_active, 3)
        self.assertEqual(result["hn_algolia"]["status"], "COMPLETED")
        self.assertEqual(result["remotive"]["status"], "COMPLETED")
        self.assertEqual(result["github"]["status"], "ERROR")

    async def test_invalid_concurrency_is_rejected(self):
        with self.assertRaises(ValueError):
            await _ingest_registered_sources(max_concurrency=0)


if __name__ == "__main__":
    unittest.main()
