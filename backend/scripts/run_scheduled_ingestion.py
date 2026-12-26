"""Run due registered ingestion connectors with bounded source concurrency."""

from __future__ import annotations

import asyncio
import logging

from app.workers.run_once import run_source_once


CONNECTOR_ORDER = ("hn_algolia", "github", "remotive")
MAX_CONCURRENT_SOURCE_RUNS = 3


async def run_all_sources() -> int:
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_SOURCE_RUNS)

    async def run_one(connector_name: str) -> tuple[str, int]:
        async with semaphore:
            try:
                outcome = await run_source_once(connector_name)
                print(
                    f"source={outcome.source_name} connector={outcome.connector_name} "
                    f"status={outcome.status} inserted={outcome.inserted_event_count} "
                    f"skipped_ids={outcome.skipped_native_id_count} "
                    f"quarantined={outcome.quarantined_event_count}"
                )
                return connector_name, int(
                    outcome.status in {"FAILED", "DEAD_LETTER"}
                )
            except Exception as exc:
                logging.exception(
                    "Scheduled ingestion escaped for connector %s (%s).",
                    connector_name,
                    type(exc).__name__,
                )
                return connector_name, 1

    outcomes = await asyncio.gather(
        *(run_one(connector_name) for connector_name in CONNECTOR_ORDER)
    )
    failures = sum(failure for _, failure in outcomes)
    print(
        f"scheduled_sources={len(CONNECTOR_ORDER)} "
        f"failed_sources={failures} "
        f"max_concurrency={MAX_CONCURRENT_SOURCE_RUNS}"
    )
    return 1 if failures else 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return asyncio.run(run_all_sources())


if __name__ == "__main__":
    raise SystemExit(main())
