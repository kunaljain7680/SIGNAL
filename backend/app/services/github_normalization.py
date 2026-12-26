"""Normalize GitHub snapshots, releases, and topic observations by discovery scope."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.normalized_event import NormalizedEvent
from app.models.source import Source
from app.models.source_event import SourceEvent
from app.models.source_event_scope import SourceEventScope
from app.models.technology import Technology


GITHUB_SCOPE_INVENTORY_PATH = (
    Path(__file__).resolve().parents[1]
    / "ingestion"
    / "scopes"
    / "github_scopes.json"
)
NORMALIZATION_INSERT_BATCH_SIZE = 1_000


def load_github_scope_technology_map(
    inventory_path: Path = GITHUB_SCOPE_INVENTORY_PATH,
) -> dict[str, str]:
    """Return the approved mapping from GitHub scope keys to technology slugs."""
    try:
        inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Cannot load GitHub normalization scope inventory: {exc}"
        ) from exc

    if (
        not isinstance(inventory, dict)
        or inventory.get("approval_status") != "approved"
        or inventory.get("owner_review_required") is not False
    ):
        raise RuntimeError(
            "GitHub normalization requires an owner-approved scope inventory."
        )

    technologies = inventory.get("technologies")
    if not isinstance(technologies, list):
        raise ValueError("GitHub inventory technologies must be a list.")

    scope_to_slug: dict[str, str] = {}
    for technology in technologies:
        if not isinstance(technology, dict):
            raise ValueError("GitHub technology inventory entries must be objects.")
        slug = technology.get("technology_slug")
        if not isinstance(slug, str) or not slug.strip():
            raise ValueError("Every GitHub inventory technology needs a slug.")

        repositories = technology.get("repositories", [])
        if not isinstance(repositories, list):
            raise ValueError(
                f"GitHub repositories for technology {slug!r} must be a list."
            )

        scope_keys = []
        for repository in repositories:
            if not isinstance(repository, dict):
                raise ValueError("GitHub repository entries must be objects.")
            owner = repository.get("owner")
            name = repository.get("name")
            if (
                not isinstance(owner, str)
                or not owner.strip()
                or not isinstance(name, str)
                or not name.strip()
            ):
                raise ValueError("GitHub repository entries need owner and name.")
            scope_keys.append(f"repo:{owner.strip()}/{name.strip()}")

        topic = technology.get("topic")
        if topic is not None:
            if not isinstance(topic, str) or not topic.strip():
                raise ValueError(
                    f"GitHub topic for technology {slug!r} must be non-empty text."
                )
            scope_keys.append(f"topic:{topic.strip()}")

        for scope_key in scope_keys:
            existing = scope_to_slug.get(scope_key)
            if existing is not None and existing != slug:
                raise ValueError(
                    f"GitHub scope {scope_key!r} maps to multiple technologies."
                )
            scope_to_slug[scope_key] = slug

    return scope_to_slug


def _parse_datetime(value: Any, fallback: datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = f"{normalized[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            parsed = fallback
    else:
        parsed = fallback

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _optional_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def normalize_github_event(
    source_event: SourceEvent,
    technology_id: uuid.UUID,
    technology_mention_text: str,
) -> NormalizedEvent | None:
    """Convert one supported GitHub raw event into a canonical normalized row."""
    raw = source_event.raw_payload
    if not isinstance(raw, dict):
        return None

    native_id = source_event.source_native_id
    fetched_at = source_event.fetched_at

    if native_id.startswith("snapshot:"):
        full_name = _optional_text(raw.get("full_name"))
        if full_name is None:
            return None

        description = _optional_text(raw.get("description"))
        stars = raw.get("stargazers_count")
        forks = raw.get("forks_count")
        details = []
        if isinstance(stars, int) and not isinstance(stars, bool):
            details.append(f"{stars} stars")
        if isinstance(forks, int) and not isinstance(forks, bool):
            details.append(f"{forks} forks")

        summary_parts = [f"GitHub repository snapshot: {full_name}"]
        if details:
            details_text = ", ".join(details)
            summary_parts.append(details_text)
        if description:
            summary_parts.append(description)

        event_type = "repository_snapshot"
        summary_text = " — ".join(summary_parts)
        occurred_at = _parse_datetime(raw.get("updated_at"), fetched_at)
        source_url = _optional_text(raw.get("html_url"))

    elif native_id.startswith("release:"):
        release_name = (
            _optional_text(raw.get("name"))
            or _optional_text(raw.get("tag_name"))
        )
        if release_name is None:
            return None

        repository = _optional_text(raw.get("target_commitish"))
        body = _optional_text(raw.get("body"))
        summary_parts = [f"GitHub release: {release_name}"]
        if repository:
            summary_parts.append(f"target {repository}")
        if body:
            summary_parts.append(body[:1_000])

        event_type = "release_announcement"
        summary_text = " — ".join(summary_parts)
        occurred_at = _parse_datetime(
            raw.get("published_at") or raw.get("created_at"),
            fetched_at,
        )
        source_url = _optional_text(raw.get("html_url"))

    elif native_id.startswith("topic:"):
        topic = _optional_text(raw.get("topic"))
        count = raw.get("total_count")
        if (
            topic is None
            or not isinstance(count, int)
            or isinstance(count, bool)
            or count < 0
        ):
            return None

        event_type = "topic_repository_count"
        summary_text = (
            f"GitHub topic {topic!r} currently reports {count} repositories."
        )
        occurred_at = _parse_datetime(fetched_at, fetched_at)
        source_url = f"https://github.com/topics/{topic}"

    else:
        return None

    if not isinstance(technology_mention_text, str) or not technology_mention_text.strip():
        raise ValueError("GitHub normalization requires a technology mention.")

    return NormalizedEvent(
        source_event_id=source_event.id,
        technology_mention_text=technology_mention_text.strip(),
        resolved_technology_id=technology_id,
        event_type=event_type,
        occurred_at=occurred_at,
        summary_text=summary_text,
        source_url=source_url,
    )


async def normalize_github_scoped_events(
    db: AsyncSession,
    inventory_path: Path = GITHUB_SCOPE_INVENTORY_PATH,
) -> int:
    """Normalize pending GitHub rows using approved, persisted discovery scopes.

    The curated scope association is authoritative deterministic attribution.
    If a raw event has more than one scope, earliest recorded scope wins, then
    scope_key provides a stable tie-breaker. Existing normalized rows are not
    reassigned. Inserts are idempotent and batched.
    """
    scope_to_slug = load_github_scope_technology_map(inventory_path)
    if not scope_to_slug:
        return 0

    technology_result = await db.execute(
        select(Technology.id, Technology.slug, Technology.canonical_name).where(
            Technology.status == "active",
            Technology.slug.in_(sorted(set(scope_to_slug.values()))),
        )
    )
    technology_data = {
        slug: (technology_id, canonical_name)
        for technology_id, slug, canonical_name in technology_result.all()
    }
    if not technology_data:
        return 0

    statement = (
        select(SourceEvent, SourceEventScope.scope_key)
        .join(Source, SourceEvent.source_id == Source.id)
        .join(
            SourceEventScope,
            SourceEventScope.source_event_id == SourceEvent.id,
        )
        .outerjoin(
            NormalizedEvent,
            NormalizedEvent.source_event_id == SourceEvent.id,
        )
        .where(
            Source.type == "github",
            NormalizedEvent.id.is_(None),
            SourceEventScope.scope_key.in_(list(scope_to_slug)),
        )
        .order_by(
            SourceEventScope.recorded_at.asc(),
            SourceEventScope.scope_key.asc(),
            SourceEvent.id.asc(),
        )
    )
    result = await db.execute(statement)
    scoped_rows = result.all()

    normalized_records: list[dict[str, Any]] = []
    seen_source_event_ids: set[uuid.UUID] = set()
    for source_event, scope_key in scoped_rows:
        if source_event.id in seen_source_event_ids:
            continue
        seen_source_event_ids.add(source_event.id)

        technology_slug = scope_to_slug.get(scope_key)
        technology_data_for_scope = technology_data.get(technology_slug)
        if technology_data_for_scope is None:
            continue
        technology_id, canonical_name = technology_data_for_scope

        normalized_event = normalize_github_event(
            source_event,
            technology_id,
            canonical_name,
        )
        if normalized_event is None:
            continue

        normalized_records.append(
            {
                "source_event_id": normalized_event.source_event_id,
                "technology_mention_text": normalized_event.technology_mention_text,
                "resolved_technology_id": normalized_event.resolved_technology_id,
                "event_type": normalized_event.event_type,
                "occurred_at": normalized_event.occurred_at,
                "summary_text": normalized_event.summary_text,
                "source_url": normalized_event.source_url,
            }
        )

    if not normalized_records:
        return 0

    inserted_count = 0
    for start in range(0, len(normalized_records), NORMALIZATION_INSERT_BATCH_SIZE):
        batch = normalized_records[start : start + NORMALIZATION_INSERT_BATCH_SIZE]
        insert_statement = insert(NormalizedEvent).values(batch)
        insert_statement = insert_statement.on_conflict_do_nothing(
            index_elements=["source_event_id"]
        )
        insert_result = await db.execute(insert_statement)
        inserted_count += max(0, int(insert_result.rowcount or 0))

    await db.commit()
    return inserted_count
