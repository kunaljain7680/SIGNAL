"""add versioned configuration for deterministic signal and recommendation scoring

Revision ID: d8a31f6c9b20
Revises: c4a8f3d19e72
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d8a31f6c9b20"
down_revision: Union[str, None] = "c4a8f3d19e72"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "scoring_config",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version", name="uq_scoring_config_version"),
    )
    op.create_index(
        "uq_scoring_config_single_active",
        "scoring_config",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active IS TRUE"),
    )

    op.execute(
        """
        INSERT INTO scoring_config (version, config, is_active, description)
        VALUES (
            1,
            '{
              "source_weights": {"jobs": 0.40, "github": 0.35, "hn": 0.25},
              "baseline_floor": 2.0,
              "momentum_min": -1.0,
              "momentum_max": 3.0,
              "momentum_weight": 0.60,
              "acceleration_weight": 0.40,
              "hype_penalty": 0.30,
              "hype_threshold": 25.0,
              "learn_now": {"signal_min": 75.0, "relevance_min": 65.0, "confidence_min": 0.60},
              "watch": {"signal_min": 55.0, "relevance_min": 45.0, "confidence_watch_below": 0.60},
              "later": {"relevance_max": 40.0},
              "hype_risk": {"relevance_max": 50.0}
            }'::jsonb,
            TRUE,
            'Initial locked architecture weights and H/J category thresholds.'
        )
        """
    )


def downgrade() -> None:
    op.drop_index("uq_scoring_config_single_active", table_name="scoring_config")
    op.drop_table("scoring_config")
