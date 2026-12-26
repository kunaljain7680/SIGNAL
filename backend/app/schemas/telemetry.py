import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


TelemetryEventType = Literal[
    "ignored",
    "marked_learning",
    "completed_learning",
    "saved",
    "viewed",
    "opened_evidence",
]


class TelemetryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    technology_id: uuid.UUID
    event_type: TelemetryEventType
    metadata: dict[str, str | int | float | bool] = Field(default_factory=dict)


class TelemetryResponse(BaseModel):
    id: uuid.UUID
    technology_id: uuid.UUID
    event_type: str
    occurred_at: datetime


class RecommendationFeedbackCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation_id: uuid.UUID
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1_000)


class RecommendationFeedbackResponse(BaseModel):
    id: uuid.UUID
    recommendation_id: uuid.UUID
    technology_id: uuid.UUID
    rating: int
    comment: str | None
    created_at: datetime
