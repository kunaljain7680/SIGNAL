"""add append-only feedback telemetry and nightly domain affinity

Revision ID: a3d97e51c620
Revises: e2f5a7c91d34
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a3d97e51c620"
down_revision: Union[str, None] = "e2f5a7c91d34"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.create_table(
        "telemetry_events",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("technology_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "event_type IN ('ignored', 'marked_learning', 'completed_learning', "
            "'saved', 'viewed', 'opened_evidence', 'explicit_rating')",
            name="check_telemetry_event_type",
        ),
        sa.CheckConstraint(
            "(event_type = 'explicit_rating' AND rating BETWEEN 1 AND 5) "
            "OR (event_type <> 'explicit_rating' AND rating IS NULL)",
            name="check_telemetry_event_rating",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_telemetry_events_user",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["technology_id"],
            ["technologies.id"],
            name="fk_telemetry_events_technology",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_telemetry_events_pending",
        "telemetry_events",
        ["processed_at", "occurred_at"],
        postgresql_where=sa.text("processed_at IS NULL"),
    )
    op.create_index(
        "idx_telemetry_events_user_occurred",
        "telemetry_events",
        ["user_id", "occurred_at"],
    )

    op.create_table(
        "recommendation_feedback",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("recommendation_id", sa.UUID(), nullable=False),
        sa.Column("technology_id", sa.UUID(), nullable=False),
        sa.Column("telemetry_event_id", sa.UUID(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "rating BETWEEN 1 AND 5",
            name="check_recommendation_feedback_rating",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_recommendation_feedback_user",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["recommendation_id"],
            ["recommendations.id"],
            name="fk_recommendation_feedback_recommendation",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["technology_id"],
            ["technologies.id"],
            name="fk_recommendation_feedback_technology",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["telemetry_event_id"],
            ["telemetry_events.id"],
            name="fk_recommendation_feedback_telemetry",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "telemetry_event_id",
            name="uq_recommendation_feedback_telemetry_event",
        ),
    )
    op.create_index(
        "idx_recommendation_feedback_user_created",
        "recommendation_feedback",
        ["user_id", "created_at"],
    )

    op.create_table(
        "user_domain_affinity",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("domain_tag", sa.Text(), nullable=False),
        sa.Column("affinity_score", sa.Float(), server_default=sa.text("0"), nullable=False),
        sa.Column("event_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "last_updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "affinity_score >= -0.3 AND affinity_score <= 0.3",
            name="check_user_domain_affinity_score",
        ),
        sa.CheckConstraint(
            "event_count >= 0",
            name="check_user_domain_affinity_event_count",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_domain_affinity_user",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "domain_tag",
            name="uq_user_domain_affinity",
        ),
    )
    op.create_index(
        "idx_user_domain_affinity_user",
        "user_domain_affinity",
        ["user_id", "domain_tag"],
    )


def downgrade() -> None:
    op.drop_index("idx_user_domain_affinity_user", table_name="user_domain_affinity")
    op.drop_table("user_domain_affinity")
    op.drop_index(
        "idx_recommendation_feedback_user_created",
        table_name="recommendation_feedback",
    )
    op.drop_table("recommendation_feedback")
    op.drop_index("idx_telemetry_events_user_occurred", table_name="telemetry_events")
    op.drop_index("idx_telemetry_events_pending", table_name="telemetry_events")
    op.drop_table("telemetry_events")
