import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class TechnologyCandidate(Base):
    __tablename__ = "technology_candidates"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    mention_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    mention_text: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_canonical_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    matched_technology_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("technologies.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_known_alias: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_new_technology: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_noise: Mapped[bool] = mapped_column(Boolean, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    first_normalized_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("normalized_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    occurrence_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'merged')",
            name="check_technology_candidate_status",
        ),
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="check_technology_candidate_confidence",
        ),
        CheckConstraint(
            "occurrence_count >= 1",
            name="check_technology_candidate_occurrence_count",
        ),
        Index("idx_technology_candidates_status", "status", "updated_at"),
    )
