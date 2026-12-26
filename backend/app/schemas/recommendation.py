import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class RecommendationResponse(BaseModel):
    id: uuid.UUID
    technology_id: uuid.UUID
    canonical_name: str
    description: str | None
    domain_tags: list[str]
    category: str
    signal_score: float
    relevance_score: float
    confidence: float
    hype_score: float
    reasoning_text: str | None
    scoring_config_version: int
    recommendation_date: date
    updated_at: datetime
    stale: bool = False


class RecommendationHistoryResponse(BaseModel):
    technology_id: uuid.UUID
    canonical_name: str
    previous_category: str | None
    new_category: str
    changed_at: datetime

class RecommendationJobStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    recommendation_date: date
    status: str
    current_step: str
    retry_count: int
    next_retry_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime
    error_message: str | None

