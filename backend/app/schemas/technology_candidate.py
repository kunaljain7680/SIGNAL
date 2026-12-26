import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TechnologyCandidateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    mention_text: str
    suggested_canonical_name: str | None
    matched_technology_id: uuid.UUID | None
    is_known_alias: bool
    is_new_technology: bool
    is_noise: bool
    confidence: float
    reasoning: str | None
    status: str
    occurrence_count: int
    created_at: datetime
    updated_at: datetime


class CandidateReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["approve_alias", "create_technology", "reject"]
    technology_id: uuid.UUID | None = None
    canonical_name: str | None = Field(default=None, min_length=2, max_length=120)
    slug: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2_000)
    domain_tags: list[str] = Field(default_factory=list, max_length=12)
    learning_effort_hours_estimate: int | None = Field(default=None, ge=1, le=10_000)

class TechnologyRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mention_text: str = Field(min_length=2, max_length=120)
    context: str | None = Field(default=None, max_length=500)

