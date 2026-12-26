import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class UserDomainAffinity(Base):
    __tablename__ = "user_domain_affinity"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    domain_tag: Mapped[str] = mapped_column(Text, nullable=False)
    affinity_score: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    event_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint(
            "affinity_score >= -0.3 AND affinity_score <= 0.3",
            name="check_user_domain_affinity_score",
        ),
        CheckConstraint("event_count >= 0", name="check_user_domain_affinity_event_count"),
        UniqueConstraint("user_id", "domain_tag", name="uq_user_domain_affinity"),
    )
