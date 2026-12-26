"""PostgreSQL-backed acceptance checks for the most important Phase 10 guarantees."""

from __future__ import annotations

import asyncio
import os
import time
import unittest
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, event, func, select

from app.core.database import AsyncSessionLocal, engine
from app.ingestion.contracts import AuthConfig, FetchResult, RateLimitConfig, RawEvent
from app.models.ingestion_run import IngestionRun
from app.models.user import User
from app.models.career_profile import CareerProfile
from app.models.recommendation_job import RecommendationJob
from app.models.signal_snapshot import SignalSnapshot
from app.models.source import Source
from app.models.source_event import SourceEvent
from app.services.trend_engine import compute_signal_snapshots
from app.workers.run_once import run_source_once
from app.workers.recommendation_job_runner import run_recommendation_job


RUN_POSTGRES_ACCEPTANCE = os.environ.get("SIGNAL_RUN_POSTGRES_ACCEPTANCE") == "1"


class _StaticBatchConnector:
    name = "acceptance_batch"
    rate_limit = RateLimitConfig(min_run_interval_s=0, min_request_interval_s=0.0)
    auth = AuthConfig(required_env=())

    def __init__(self, events: list[RawEvent]) -> None:
        self.events = events

    async def scopes(self) -> list[str]:
        return ["acceptance"]

    async def fetch_since(self, scope_key: str, cursor: dict) -> FetchResult:
        return FetchResult(events=self.events, next_cursor={"count": len(self.events)})


@unittest.skipUnless(
    RUN_POSTGRES_ACCEPTANCE,
    "Set SIGNAL_RUN_POSTGRES_ACCEPTANCE=1 to run PostgreSQL acceptance tests.",
)
class TestPostgreSQLAcceptance(unittest.IsolatedAsyncioTestCase):
    async def asyncTearDown(self) -> None:
        # Each IsolatedAsyncioTestCase method runs on a new event loop.
        # Dispose pooled asyncpg connections before that loop is closed.
        await engine.dispose()

    async def test_concurrent_same_user_date_jobs_create_one_database_job(self) -> None:
        user_id = uuid.uuid4()
        run_date = datetime.now(timezone.utc).date()
        email = f"signal-acceptance-{user_id}@example.test"

        async with AsyncSessionLocal() as session:
            async with session.begin():
                session.add(
                    User(
                        id=user_id,
                        email=email,
                        password_hash="acceptance-only-not-a-login-hash",
                        is_active=True,
                    )
                )
                await session.flush()
                session.add(
                    CareerProfile(
                        user_id=user_id,
                        career_goal="Backend engineering",
                        experience_level="junior",
                        target_domains=["backend"],
                        interests=["backend"],
                    )
                )

        try:
            results = await asyncio.wait_for(
                asyncio.gather(
                    run_recommendation_job(
                        user_id,
                        recommendation_date=run_date,
                        session_factory=AsyncSessionLocal,
                    ),
                    run_recommendation_job(
                        user_id,
                        recommendation_date=run_date,
                        session_factory=AsyncSessionLocal,
                    ),
                ),
                timeout=30,
            )

            self.assertTrue(
                all(result.status in {"RUNNING", "COMPLETED"} for result in results)
            )
            async with AsyncSessionLocal() as session:
                rows = await session.scalars(
                    select(RecommendationJob).where(
                        RecommendationJob.user_id == user_id,
                        RecommendationJob.recommendation_date == run_date,
                    )
                )
                jobs = list(rows)
                self.assertEqual(len(jobs), 1)
                self.assertEqual(jobs[0].status, "COMPLETED")
                self.assertEqual(jobs[0].idempotency_key, f"rec_{user_id}_{run_date.isoformat()}")
        finally:
            async with AsyncSessionLocal() as session:
                async with session.begin():
                    await session.execute(
                        delete(RecommendationJob).where(RecommendationJob.user_id == user_id)
                    )
                    await session.execute(
                        delete(CareerProfile).where(CareerProfile.user_id == user_id)
                    )
                    await session.execute(delete(User).where(User.id == user_id))


    async def test_signal_snapshot_write_rolls_back_as_one_transaction(self) -> None:
        now = datetime.now(timezone.utc) + timedelta(days=365)
        window_end = now.replace(hour=0, minute=0, second=0, microsecond=0)
        insert_attempts = 0

        class SimulatedSnapshotWriteFailure(RuntimeError):
            pass

        def fail_second_snapshot_insert(
            connection, cursor, statement, parameters, context, executemany
        ) -> None:
            nonlocal insert_attempts
            if statement.lstrip().upper().startswith("INSERT INTO SIGNAL_SNAPSHOTS"):
                insert_attempts += 1
                if insert_attempts == 2:
                    raise SimulatedSnapshotWriteFailure("injected mid-batch write failure")

        event.listen(engine.sync_engine, "before_cursor_execute", fail_second_snapshot_insert)
        try:
            with self.assertRaises(SimulatedSnapshotWriteFailure):
                async with AsyncSessionLocal() as session:
                    await compute_signal_snapshots(session, now=now)
        finally:
            event.remove(
                engine.sync_engine,
                "before_cursor_execute",
                fail_second_snapshot_insert,
            )

        self.assertGreaterEqual(insert_attempts, 2)
        async with AsyncSessionLocal() as session:
            persisted = await session.scalar(
                select(func.count())
                .select_from(SignalSnapshot)
                .where(
                    SignalSnapshot.window_end == window_end,
                    SignalSnapshot.formula_version == "signal_v1",
                )
            )
        self.assertEqual(persisted, 0, "The failed batch must not leave a partial snapshot set.")

    async def test_thousand_event_burst_does_not_block_an_independent_source_run(self) -> None:
        source_ids = [uuid.uuid4(), uuid.uuid4()]
        source_names = [
            f"SIGNAL CI bulk {source_ids[0]}",
            f"SIGNAL CI independent {source_ids[1]}",
        ]
        sources = [
            Source(
                id=source_ids[index],
                name=source_names[index],
                type="hn",
                config={},
                cursor_state={},
                is_active=True,
                health_status="unknown",
            )
            for index in range(2)
        ]

        async with AsyncSessionLocal() as session:
            session.add_all(sources)
            await session.commit()

        bulk_events = [
            RawEvent(
                source_native_id=f"bulk-{source_ids[0]}-{index}",
                raw_payload={"id": index, "kind": "bulk"},
            )
            for index in range(1000)
        ]
        independent_events = [
            RawEvent(
                source_native_id=f"independent-{source_ids[1]}",
                raw_payload={"id": "independent", "kind": "independent"},
            )
        ]

        started = time.perf_counter()
        try:
            outcomes = await asyncio.wait_for(
                asyncio.gather(
                    run_source_once(
                        "acceptance_bulk",
                        session_factory=AsyncSessionLocal,
                        env={},
                        connector=_StaticBatchConnector(bulk_events),
                        source_identity=(source_names[0], "hn"),
                    ),
                    run_source_once(
                        "acceptance_independent",
                        session_factory=AsyncSessionLocal,
                        env={},
                        connector=_StaticBatchConnector(independent_events),
                        source_identity=(source_names[1], "hn"),
                    ),
                ),
                timeout=30,
            )
            elapsed = time.perf_counter() - started

            self.assertEqual([outcome.status for outcome in outcomes], ["COMPLETED", "COMPLETED"])
            self.assertEqual(outcomes[0].inserted_event_count, 1000)
            self.assertEqual(outcomes[1].inserted_event_count, 1)
            self.assertLess(elapsed, 30.0)

            async with AsyncSessionLocal() as session:
                bulk_count = await session.scalar(
                    select(func.count())
                    .select_from(SourceEvent)
                    .where(SourceEvent.source_id == source_ids[0])
                )
                independent_count = await session.scalar(
                    select(func.count())
                    .select_from(SourceEvent)
                    .where(SourceEvent.source_id == source_ids[1])
                )
                completed_runs = await session.scalar(
                    select(func.count())
                    .select_from(IngestionRun)
                    .where(
                        IngestionRun.source_id.in_(source_ids),
                        IngestionRun.status == "COMPLETED",
                    )
                )

            self.assertEqual(bulk_count, 1000)
            self.assertEqual(independent_count, 1)
            self.assertEqual(completed_runs, 2)
        finally:
            async with AsyncSessionLocal() as session:
                async with session.begin():
                    await session.execute(
                        delete(IngestionRun).where(IngestionRun.source_id.in_(source_ids))
                    )
                    await session.execute(
                        delete(SourceEvent).where(SourceEvent.source_id.in_(source_ids))
                    )
                    await session.execute(delete(Source).where(Source.id.in_(source_ids)))


if __name__ == "__main__":
    unittest.main()
