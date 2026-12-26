import uuid
from datetime import date, datetime

from pydantic import BaseModel


class IngestionRunAdminResponse(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    status: str
    current_step: str
    started_at: datetime
    completed_at: datetime | None
    error_message: str | None
    retry_count: int
    next_retry_at: datetime | None


class IngestionFailureAdminResponse(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    source_event_id: uuid.UUID | None
    scope_key: str
    source_native_id: str | None
    error_type: str
    error_message: str
    status: str
    retry_count: int
    created_at: datetime
    resolved_at: datetime | None


class RecommendationJobAdminResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    recommendation_date: date
    idempotency_key: str
    status: str
    current_step: str
    retry_count: int
    next_retry_at: datetime | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
