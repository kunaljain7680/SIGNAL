"""Run each registered ingestion connector once, isolating source failures."""

from __future__ import annotations

import asyncio
import logging

from app.workers.run_once import run_source_once


CONNECTOR_ORDER = ("hn_algolia", "github", "remotive")


async def run_all_sources() -> int:
    failures = 0
    for connector_name in CONNECTOR_ORDER:
        try:
            outcome = await run_source_once(connector_name)
            print(
                f"source={outcome.source_name} connector={outcome.connector_name} "
                f"status={outcome.status} inserted={outcome.inserted_event_count} "
                f"skipped_ids={outcome.skipped_native_id_count} "
                f"quarantined={outcome.quarantined_event_count}"
            )
            if outcome.status in {"FAILED", "DEAD_LETTER"}:
                failures += 1
        except Exception as exc:
            failures += 1
            logging.exception(
                "Scheduled ingestion escaped for connector %s (%s).",
                connector_name,
                type(exc).__name__,
            )
    print(f"scheduled_sources={len(CONNECTOR_ORDER)} failed_sources={failures}")
    return 1 if failures else 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return asyncio.run(run_all_sources())


if __name__ == "__main__":
    raise SystemExit(main())
