"""Deterministic multi-source trend scoring over persisted, resolved evidence."""

from __future__ import annotations

import math
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.normalized_event import NormalizedEvent
from app.models.signal_snapshot import SignalSnapshot
from app.models.scoring_config import ScoringConfig
from app.models.source import Source
from app.models.source_event import SourceEvent
from app.models.technology import Technology


FORMULA_VERSION = "signal_v1"
HISTORY_DAYS = 35
CURRENT_WINDOW_DAYS = 7
BASELINE_WEEKS = 3
SOURCE_TYPES = ("jobs", "github", "hn")
DEFAULT_CONFIG: dict[str, Any] = {
    "source_weights": {"jobs": 0.40, "github": 0.35, "hn": 0.25},
    "baseline_floor": 2.0,
    "momentum_min": -1.0,
    "momentum_max": 3.0,
    "momentum_weight": 0.60,
    "acceleration_weight": 0.40,
    "hype_penalty": 0.30,
}


@dataclass(frozen=True)
class SourceMetrics:
    reported: bool
    current_7d_count: float
    last_7d_count: float
    baseline_avg_7d: float
    previous_baseline_avg_7d: float
    momentum: float
    previous_momentum: float
    acceleration: float
    source_score: float
    direction: int


@dataclass(frozen=True)
class TrendComponents:
    weighted_signal: float
    confidence: float
    agreement_factor: float
    hype_score: float
    final_score: float
    momentum: float
    source_scores: dict[str, float]


@dataclass(frozen=True)
class TrendRunSummary:
    technologies_examined: int
    snapshots_inserted: int
    snapshots_already_present: int
    sources_reporting: dict[str, bool]
    window_start: datetime
    window_end: datetime


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def scale_0_100(value: float, minimum: float = -1.0, maximum: float = 3.0) -> float:
    if maximum <= minimum:
        raise ValueError("Scale maximum must be greater than minimum.")
    return clamp((value - minimum) / (maximum - minimum) * 100.0, 0.0, 100.0)


def compute_source_metrics(
    *,
    current_7d_count: float,
    last_7d_count: float,
    baseline_avg_7d: float,
    previous_baseline_avg_7d: float,
    reported: bool,
    config: dict[str, Any] | None = None,
) -> SourceMetrics:
    cfg = config or DEFAULT_CONFIG
    floor = float(cfg.get("baseline_floor", 2.0))
    momentum_min = float(cfg.get("momentum_min", -1.0))
    momentum_max = float(cfg.get("momentum_max", 3.0))
    momentum_weight = float(cfg.get("momentum_weight", 0.60))
    acceleration_weight = float(cfg.get("acceleration_weight", 0.40))

    values = (
        current_7d_count,
        last_7d_count,
        baseline_avg_7d,
        previous_baseline_avg_7d,
    )
    if any(not math.isfinite(float(value)) or float(value) < 0 for value in values):
        raise ValueError("Source activity counts must be finite and non-negative.")

    if not reported:
        return SourceMetrics(
            False,
            current_7d_count,
            last_7d_count,
            baseline_avg_7d,
            previous_baseline_avg_7d,
            0.0,
            0.0,
            0.0,
            0.0,
            0,
        )

    current_momentum = clamp(
        (current_7d_count - baseline_avg_7d) / max(baseline_avg_7d, floor),
        momentum_min,
        momentum_max,
    )
    previous_momentum = clamp(
        (last_7d_count - previous_baseline_avg_7d)
        / max(previous_baseline_avg_7d, floor),
        momentum_min,
        momentum_max,
    )
    acceleration = current_momentum - previous_momentum
    combined = clamp(
        momentum_weight * current_momentum + acceleration_weight * acceleration,
        momentum_min,
        momentum_max,
    )

    # A source that is healthy but has no evidence for this technology reports
    # a true zero, not a neutral 25-point score from the linear scale.
    if (
        current_7d_count == 0
        and last_7d_count == 0
        and baseline_avg_7d == 0
        and previous_baseline_avg_7d == 0
    ):
        score = 0.0
    else:
        score = scale_0_100(combined, momentum_min, momentum_max)

    if current_momentum > 0.05:
        direction = 1
    elif current_momentum < -0.05:
        direction = -1
    else:
        direction = 0

    return SourceMetrics(
        reported=True,
        current_7d_count=float(current_7d_count),
        last_7d_count=float(last_7d_count),
        baseline_avg_7d=float(baseline_avg_7d),
        previous_baseline_avg_7d=float(previous_baseline_avg_7d),
        momentum=float(current_momentum),
        previous_momentum=float(previous_momentum),
        acceleration=float(acceleration),
        source_score=float(score),
        direction=direction,
    )


def combine_source_metrics(
    source_metrics: dict[str, SourceMetrics],
    config: dict[str, Any] | None = None,
) -> TrendComponents:
    cfg = config or DEFAULT_CONFIG
    weights = cfg.get("source_weights", DEFAULT_CONFIG["source_weights"])
    reported = {
        name: metrics
        for name, metrics in source_metrics.items()
        if name in SOURCE_TYPES and metrics.reported
    }
    if not reported:
        return TrendComponents(
            weighted_signal=0.0,
            confidence=0.0,
            agreement_factor=0.0,
            hype_score=0.0,
            final_score=0.0,
            momentum=0.0,
            source_scores={},
        )

    weight_total = sum(float(weights.get(name, 0.0)) for name in reported)
    if weight_total <= 0:
        raise ValueError("At least one reported source must have a positive weight.")
    weighted_signal = sum(
        float(weights.get(name, 0.0)) * metrics.source_score
        for name, metrics in reported.items()
    ) / weight_total

    directions = [metrics.direction for metrics in reported.values()]
    if len(directions) == 1:
        agreement_factor = 0.5
    else:
        direction_counts = {
            direction: directions.count(direction)
            for direction in set(directions)
        }
        largest_agreement = max(direction_counts.values())
        agreement_factor = 1.0 if largest_agreement >= 2 else 0.7

    confidence = (len(reported) / 3.0) * agreement_factor

    adoption_scores = [
        reported[name].source_score
        for name in ("jobs", "github")
        if name in reported
    ]
    hype_score = 0.0
    if "hn" in reported and adoption_scores:
        hype_score = max(
            0.0,
            reported["hn"].source_score
            - (sum(adoption_scores) / len(adoption_scores)),
        )

    signal_after_hype = clamp(
        weighted_signal - float(cfg.get("hype_penalty", 0.30)) * hype_score,
        0.0,
        100.0,
    )
    final_score = signal_after_hype * (0.5 + 0.5 * confidence)

    momentum_weight_total = sum(float(weights.get(name, 0.0)) for name in reported)
    overall_momentum = sum(
        float(weights.get(name, 0.0)) * metrics.momentum
        for name, metrics in reported.items()
    ) / momentum_weight_total

    return TrendComponents(
        weighted_signal=float(weighted_signal),
        confidence=float(confidence),
        agreement_factor=float(agreement_factor),
        hype_score=float(hype_score),
        final_score=float(final_score),
        momentum=float(overall_momentum),
        source_scores={
            name: float(metrics.source_score)
            for name, metrics in reported.items()
        },
    )


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Trend timestamps must be timezone-aware.")
    return value.astimezone(timezone.utc)


def _window_end(now: datetime) -> datetime:
    current = _utc(now)
    return current.replace(hour=0, minute=0, second=0, microsecond=0)


def _source_reports(
    source: Source,
    now: datetime,
) -> bool:
    if not source.is_active or source.health_status == "down":
        return False
    if source.last_run_at is None:
        return False
    config = source.config if isinstance(source.config, dict) else {}
    interval = config.get("schedule_interval_s", 86_400)
    if not isinstance(interval, int) or isinstance(interval, bool) or interval <= 0:
        interval = 86_400
    freshness_seconds = max(interval * 2, 48 * 60 * 60)
    last_run_at = _utc(source.last_run_at)
    age = (_utc(now) - last_run_at).total_seconds()
    return age <= freshness_seconds


def _event_activity(
    technology_rows: list[
        tuple[str, str, datetime, str, dict[str, Any], uuid.UUID | None]
    ],
) -> dict[str, list[tuple[datetime, float]]]:
    activity: dict[str, list[tuple[datetime, float]]] = {
        "hn": [],
        "github": [],
        "jobs": [],
    }
    github_snapshots: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
    topic_snapshots: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
    clustered_source_events: set[tuple[str, uuid.UUID]] = set()

    for (
        source_type,
        event_type,
        occurred_at,
        native_id,
        payload,
        evidence_cluster_id,
    ) in technology_rows:
        if source_type == "hn" and event_type == "discussion_mention":
            if evidence_cluster_id is None:
                continue
            key = (source_type, evidence_cluster_id)
            if key not in clustered_source_events:
                activity["hn"].append((occurred_at, 1.0))
                clustered_source_events.add(key)
        elif source_type == "jobs" and event_type == "job_posting":
            if evidence_cluster_id is None:
                continue
            key = (source_type, evidence_cluster_id)
            if key not in clustered_source_events:
                activity["jobs"].append((occurred_at, 1.0))
                clustered_source_events.add(key)
        elif source_type == "github":
            if event_type == "release_announcement":
                if evidence_cluster_id is None:
                    continue
                key = (source_type, evidence_cluster_id)
                if key not in clustered_source_events:
                    activity["github"].append((occurred_at, 1.0))
                    clustered_source_events.add(key)
            elif event_type == "repository_snapshot":
                repo_id = str(payload.get("id") or native_id)
                github_snapshots.setdefault(repo_id, []).append((occurred_at, payload))
            elif event_type == "topic_repository_count":
                topic = str(payload.get("topic") or native_id)
                topic_snapshots.setdefault(topic, []).append((occurred_at, payload))

    for snapshots in github_snapshots.values():
        previous_stars: int | None = None
        previous_forks: int | None = None
        for occurred_at, payload in sorted(snapshots, key=lambda item: item[0]):
            stars = payload.get("stargazers_count")
            forks = payload.get("forks_count")
            if (
                isinstance(stars, int)
                and not isinstance(stars, bool)
                and isinstance(forks, int)
                and not isinstance(forks, bool)
            ):
                if previous_stars is not None and previous_forks is not None:
                    delta = max(0, stars - previous_stars) + max(
                        0, forks - previous_forks
                    )
                    if delta:
                        activity["github"].append((occurred_at, float(delta)))
                previous_stars = stars
                previous_forks = forks

    for snapshots in topic_snapshots.values():
        previous_count: int | None = None
        for occurred_at, payload in sorted(snapshots, key=lambda item: item[0]):
            count = payload.get("total_count")
            if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
                if previous_count is not None:
                    delta = max(0, count - previous_count)
                    if delta:
                        activity["github"].append((occurred_at, float(delta)))
                previous_count = count

    return activity


def _count_window(
    observations: list[tuple[datetime, float]],
    start: datetime,
    end: datetime,
) -> float:
    return sum(value for occurred_at, value in observations if start <= occurred_at < end)


async def _load_active_config(db: AsyncSession) -> tuple[int, dict[str, Any]]:
    config = await db.scalar(
        select(ScoringConfig)
        .where(ScoringConfig.is_active.is_(True))
        .order_by(ScoringConfig.version.desc())
        .limit(1)
    )
    if config is None:
        return 1, dict(DEFAULT_CONFIG)
    return int(config.version), dict(config.config)


async def compute_signal_snapshots(
    db: AsyncSession,
    *,
    now: datetime | None = None,
) -> TrendRunSummary:
    """Compute and persist one deterministic multi-source snapshot per active tech."""
    current_time = _utc(now or datetime.now(timezone.utc))
    window_end = _window_end(current_time)
    window_start = window_end - timedelta(days=CURRENT_WINDOW_DAYS)
    history_start = window_end - timedelta(days=HISTORY_DAYS)
    last_week_start = window_end - timedelta(days=14)
    current_baseline_start = window_end - timedelta(days=28)
    previous_baseline_start = window_end - timedelta(days=35)

    config_version, config = await _load_active_config(db)

    tech_result = await db.scalars(
        select(Technology)
        .where(Technology.status == "active")
        .order_by(Technology.canonical_name.asc())
    )
    technologies = list(tech_result)
    if not technologies:
        return TrendRunSummary(
            0,
            0,
            0,
            {source: False for source in SOURCE_TYPES},
            window_start,
            window_end,
        )

    source_result = await db.scalars(select(Source))
    source_rows = list(source_result)
    source_by_type = {source.type: source for source in source_rows}
    reporting = {
        source_type: (
            source_type in source_by_type
            and _source_reports(source_by_type[source_type], current_time)
        )
        for source_type in SOURCE_TYPES
    }

    event_result = await db.execute(
        select(
            NormalizedEvent.resolved_technology_id,
            Source.type,
            NormalizedEvent.event_type,
            NormalizedEvent.occurred_at,
            SourceEvent.source_native_id,
            SourceEvent.raw_payload,
            NormalizedEvent.evidence_cluster_id,
        )
        .join(
            SourceEvent,
            NormalizedEvent.source_event_id == SourceEvent.id,
        )
        .join(Source, SourceEvent.source_id == Source.id)
        .where(
            NormalizedEvent.resolved_technology_id.in_(
                [technology.id for technology in technologies]
            ),
            NormalizedEvent.occurred_at >= history_start,
            NormalizedEvent.occurred_at < window_end,
        )
        .order_by(NormalizedEvent.occurred_at.asc())
    )
    rows_by_technology: dict[
        uuid.UUID,
        list[tuple[str, str, datetime, str, dict[str, Any], uuid.UUID | None]],
    ] = {}
    for (
        technology_id,
        source_type,
        event_type,
        occurred_at,
        native_id,
        payload,
        evidence_cluster_id,
    ) in event_result.all():
        if technology_id is None or source_type not in SOURCE_TYPES:
            continue
        if not isinstance(payload, dict):
            payload = {}
        rows_by_technology.setdefault(technology_id, []).append(
            (
                source_type,
                event_type,
                _utc(occurred_at),
                native_id,
                payload,
                evidence_cluster_id,
            )
        )

    inserted = 0
    already_present = 0
    for technology in technologies:
        observations = _event_activity(
            rows_by_technology.get(technology.id, [])
        )
        source_metrics: dict[str, SourceMetrics] = {}
        raw_sources: dict[str, dict[str, Any]] = {}

        for source_type in SOURCE_TYPES:
            current_count = _count_window(
                observations[source_type], window_start, window_end
            )
            last_count = _count_window(
                observations[source_type], last_week_start, window_start
            )
            baseline_current = _count_window(
                observations[source_type], current_baseline_start, window_start
            ) / float(BASELINE_WEEKS)
            baseline_last = _count_window(
                observations[source_type], previous_baseline_start, last_week_start
            ) / float(BASELINE_WEEKS)

            metrics = compute_source_metrics(
                current_7d_count=current_count,
                last_7d_count=last_count,
                baseline_avg_7d=baseline_current,
                previous_baseline_avg_7d=baseline_last,
                reported=reporting[source_type],
                config=config,
            )
            source_metrics[source_type] = metrics
            raw_sources[source_type] = {
                **asdict(metrics),
                "weight": float(
                    config.get("source_weights", {}).get(
                        source_type,
                        DEFAULT_CONFIG["source_weights"][source_type],
                    )
                ),
            }

        components = combine_source_metrics(source_metrics, config)
        raw_features = {
            "formula_version": FORMULA_VERSION,
            "scoring_config_version": config_version,
            "window_days": CURRENT_WINDOW_DAYS,
            "baseline_days": 28,
            "baseline_floor": float(config.get("baseline_floor", 2.0)),
            "source_reporting": reporting,
            "sources": raw_sources,
        }
        component_scores = {
            "source_scores": components.source_scores,
            "weighted_signal": components.weighted_signal,
            "agreement_factor": components.agreement_factor,
            "confidence": components.confidence,
            "hype_score": components.hype_score,
            "hype_penalty": float(config.get("hype_penalty", 0.30)),
        }

        statement = insert(SignalSnapshot).values(
            technology_id=technology.id,
            window_start=window_start,
            window_end=window_end,
            formula_version=FORMULA_VERSION,
            raw_features=raw_features,
            component_scores=component_scores,
            momentum=components.momentum,
            hype_score=components.hype_score,
            confidence=components.confidence,
            final_score=components.final_score,
        )
        statement = statement.on_conflict_do_nothing(
            index_elements=[
                "technology_id",
                "window_end",
                "formula_version",
            ]
        )
        result = await db.execute(statement)
        if result.rowcount == 1:
            inserted += 1
        else:
            already_present += 1

    await db.commit()
    return TrendRunSummary(
        technologies_examined=len(technologies),
        snapshots_inserted=inserted,
        snapshots_already_present=already_present,
        sources_reporting=reporting,
        window_start=window_start,
        window_end=window_end,
    )
