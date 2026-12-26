"""add bounded LLM usage accounting and candidate-to-canon link

Revision ID: c4a8f3d19e72
Revises: b91e26c4d8f0
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4a8f3d19e72"
down_revision: Union[str, None] = "b91e26c4d8f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "technology_candidates",
        sa.Column("matched_technology_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_technology_candidates_matched_technology",
        "technology_candidates",
        "technologies",
        ["matched_technology_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "llm_usage",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("normalized_event_id", sa.UUID(), nullable=True),
        sa.Column("technology_candidate_id", sa.UUID(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("estimated_cost_usd", sa.Float(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("error_type", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "input_tokens IS NULL OR input_tokens >= 0",
            name="check_llm_usage_input_tokens",
        ),
        sa.CheckConstraint(
            "output_tokens IS NULL OR output_tokens >= 0",
            name="check_llm_usage_output_tokens",
        ),
        sa.CheckConstraint(
            "latency_ms >= 0",
            name="check_llm_usage_latency",
        ),
        sa.CheckConstraint(
            "estimated_cost_usd IS NULL OR estimated_cost_usd >= 0",
            name="check_llm_usage_estimated_cost",
        ),
        sa.ForeignKeyConstraint(
            ["normalized_event_id"],
            ["normalized_events.id"],
            name="fk_llm_usage_normalized_event",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["technology_candidate_id"],
            ["technology_candidates.id"],
            name="fk_llm_usage_candidate",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_llm_usage_created_at",
        "llm_usage",
        ["created_at"],
    )
    op.create_index(
        "idx_llm_usage_task_provider",
        "llm_usage",
        ["task", "provider", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_llm_usage_task_provider", table_name="llm_usage")
    op.drop_index("idx_llm_usage_created_at", table_name="llm_usage")
    op.drop_table("llm_usage")
    op.drop_constraint(
        "fk_technology_candidates_matched_technology",
        "technology_candidates",
        type_="foreignkey",
    )
    op.drop_column("technology_candidates", "matched_technology_id")
