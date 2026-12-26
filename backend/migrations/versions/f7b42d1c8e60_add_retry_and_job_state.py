"""add retry, dead-letter and checkpointed recommendation job state

Revision ID: f7b42d1c8e60
Revises: a10cf19e75b3
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f7b42d1c8e60"
down_revision: Union[str, None] = "a10cf19e75b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Phase 2's original database check omitted FAILED even though the runner
    # already used it. Keep all existing states and add FAILED explicitly.
    op.drop_constraint(
        "check_ingestion_run_status",
        "ingestion_runs",
        type_="check",
    )
    op.create_check_constraint(
        "check_ingestion_run_status",
        "ingestion_runs",
        "status IN ('PENDING', 'FETCHING', 'NORMALIZING', 'COMPLETED', "
        "'FAILED', 'RETRYING', 'DEAD_LETTER')",
    )
    op.add_column(
        "ingestion_runs",
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "ingestion_failures",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("source_event_id", sa.UUID(), nullable=True),
        sa.Column("scope_key", sa.Text(), nullable=False),
        sa.Column("source_native_id", sa.Text(), nullable=True),
        sa.Column("raw_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("raw_payload_repr", sa.Text(), nullable=True),
        sa.Column("error_type", sa.Text(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'DEAD_LETTER'"), nullable=False),
        sa.Column("retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RETRYING', 'RESOLVED', 'DEAD_LETTER')",
            name="check_ingestion_failure_status",
        ),
        sa.CheckConstraint(
            "retry_count >= 0",
            name="check_ingestion_failure_retry_count",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name="fk_ingestion_failures_source_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_event_id"],
            ["source_events.id"],
            name="fk_ingestion_failures_source_event_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_ingestion_failures_status_retry",
        "ingestion_failures",
        ["status", "next_retry_at"],
    )
    op.create_index(
        "idx_ingestion_failures_source_created",
        "ingestion_failures",
        ["source_id", "created_at"],
    )

    op.create_table(
        "recommendation_jobs",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("recommendation_date", sa.Date(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("current_step", sa.Text(), server_default=sa.text("'INIT'"), nullable=False),
        sa.Column("retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reasoning_payload", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'RETRYING', 'REASONING_DONE', "
            "'PUBLISHING', 'COMPLETED', 'FAILED', 'DEAD_LETTER')",
            name="check_recommendation_job_status",
        ),
        sa.CheckConstraint(
            "retry_count >= 0",
            name="check_recommendation_job_retry_count",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_recommendation_jobs_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_recommendation_job_idempotency_key"),
        sa.UniqueConstraint(
            "user_id",
            "recommendation_date",
            name="uq_recommendation_job_user_date",
        ),
    )
    op.create_index(
        "idx_recommendation_jobs_status_retry",
        "recommendation_jobs",
        ["status", "next_retry_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_recommendation_jobs_status_retry", table_name="recommendation_jobs")
    op.drop_table("recommendation_jobs")
    op.drop_index("idx_ingestion_failures_source_created", table_name="ingestion_failures")
    op.drop_index("idx_ingestion_failures_status_retry", table_name="ingestion_failures")
    op.drop_table("ingestion_failures")
    op.drop_column("ingestion_runs", "next_retry_at")
    op.drop_constraint("check_ingestion_run_status", "ingestion_runs", type_="check")
    op.create_check_constraint(
        "check_ingestion_run_status",
        "ingestion_runs",
        "status IN ('PENDING', 'FETCHING', 'NORMALIZING', 'COMPLETED', "
        "'RETRYING', 'DEAD_LETTER')",
    )
