import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Recommendation(Base):
    __tablename__ = "recommendations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    technology_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("technologies.id", ondelete="CASCADE"),
        nullable=False,
    )
    signal_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("signal_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    category: Mapped[str] = mapped_column(Text, nullable=False)
    signal_score: Mapped[float] = mapped_column(Float, nullable=False)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    hype_score: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    reasoning_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    scoring_config_version: Mapped[int] = mapped_column(Integer, nullable=False)
    recommendation_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint(
            "category IN ('LEARN_NOW', 'WATCH', 'LATER', 'HYPE_RISK')",
            name="check_recommendation_category",
        ),
        CheckConstraint(
            "signal_score >= 0 AND signal_score <= 100",
            name="check_recommendation_signal_score",
        ),
        CheckConstraint(
            "relevance_score >= 0 AND relevance_score <= 100",
            name="check_recommendation_relevance_score",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="check_recommendation_confidence",
        ),
        Index("idx_recommendations_user_date", "user_id", "recommendation_date", "category"),
    )
