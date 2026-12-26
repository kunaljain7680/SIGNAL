import uuid

from sqlalchemy import CheckConstraint, Float, ForeignKey, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class TechnologyRelationship(Base):
    __tablename__ = "technology_relationships"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    technology_id_a: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("technologies.id", ondelete="CASCADE"), nullable=False
    )
    technology_id_b: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("technologies.id", ondelete="CASCADE"), nullable=False
    )
    relationship_type: Mapped[str] = mapped_column(Text, nullable=False)
    strength: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("1.0")
    )

    __table_args__ = (
        CheckConstraint(
            "relationship_type IN ('related', 'successor', 'part_of')",
            name="check_technology_relationship_type",
        ),
        CheckConstraint(
            "strength >= 0.0 AND strength <= 1.0",
            name="check_technology_relationship_strength",
        ),
        UniqueConstraint(
            "technology_id_a",
            "technology_id_b",
            "relationship_type",
            name="uq_technology_relationship",
        ),
    )
