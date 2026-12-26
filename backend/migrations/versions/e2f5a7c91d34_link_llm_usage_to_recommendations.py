"""link LLM usage to recommendation jobs and published recommendations

Revision ID: e2f5a7c91d34
Revises: f7b42d1c8e60
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e2f5a7c91d34"
down_revision: Union[str, None] = "f7b42d1c8e60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.add_column("llm_usage", sa.Column("recommendation_job_id", sa.UUID(), nullable=True))
    op.add_column("llm_usage", sa.Column("recommendation_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_llm_usage_recommendation_job",
        "llm_usage",
        "recommendation_jobs",
        ["recommendation_job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_llm_usage_recommendation",
        "llm_usage",
        "recommendations",
        ["recommendation_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "idx_llm_usage_recommendation_job",
        "llm_usage",
        ["recommendation_job_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_llm_usage_recommendation_job", table_name="llm_usage")
    op.drop_constraint("fk_llm_usage_recommendation", "llm_usage", type_="foreignkey")
    op.drop_constraint("fk_llm_usage_recommendation_job", "llm_usage", type_="foreignkey")
    op.drop_column("llm_usage", "recommendation_id")
    op.drop_column("llm_usage", "recommendation_job_id")
