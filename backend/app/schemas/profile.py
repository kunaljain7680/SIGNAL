import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ExperienceLevel = Literal["junior", "mid", "senior"]


class CareerProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    career_goal: str | None = Field(default=None, max_length=1_000)
    experience_level: ExperienceLevel | None = None
    target_domains: list[str] | None = Field(default=None, max_length=30)
    interests: list[str] | None = Field(default=None, max_length=50)


class CareerProfileResponse(BaseModel):
    id: uuid.UUID
    career_goal: str | None
    experience_level: ExperienceLevel
    target_domains: list[str]
    interests: list[str]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UserSkillCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    technology_id: uuid.UUID
    status: Literal["current", "pending"] = "current"
    notes: str | None = Field(default=None, max_length=1_000)


class UserSkillUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["current", "pending"]
    notes: str | None = Field(default=None, max_length=1_000)


class UserSkillResponse(BaseModel):
    technology_id: uuid.UUID
    canonical_name: str
    status: Literal["current", "pending"]
    notes: str | None
    created_at: datetime
    completed_at: datetime | None
