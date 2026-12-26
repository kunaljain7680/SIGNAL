"""add users, career profiles, skills and persisted recommendations

Revision ID: a10cf19e75b3
Revises: d8a31f6c9b20
Create Date: 2026-12-26
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a10cf19e75b3"
down_revision: Union[str, None] = "d8a31f6c9b20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "career_profiles",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("career_goal", sa.Text(), nullable=True),
        sa.Column("experience_level", sa.Text(), server_default=sa.text("'junior'"), nullable=False),
        sa.Column("target_domains", sa.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("interests", sa.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "experience_level IN ('junior', 'mid', 'senior')",
            name="check_career_profile_experience_level",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_career_profiles_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_career_profiles_user_id"),
    )

    op.create_table(
        "user_skills",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("technology_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'current'"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('current', 'pending')",
            name="check_user_skill_status",
        ),
        sa.ForeignKeyConstraint(
            ["technology_id"],
            ["technologies.id"],
            name="fk_user_skills_technology_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_skills_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "technology_id",
            name="uq_user_skill",
        ),
    )
    op.create_index("idx_user_skills_user_status", "user_skills", ["user_id", "status"])

    op.create_table(
        "recommendations",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("technology_id", sa.UUID(), nullable=False),
        sa.Column("signal_snapshot_id", sa.UUID(), nullable=True),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("signal_score", sa.Float(), nullable=False),
        sa.Column("relevance_score", sa.Float(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("hype_score", sa.Float(), server_default=sa.text("0"), nullable=False),
        sa.Column("reasoning_text", sa.Text(), nullable=True),
        sa.Column("scoring_config_version", sa.Integer(), nullable=False),
        sa.Column("recommendation_date", sa.Date(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "category IN ('LEARN_NOW', 'WATCH', 'LATER', 'HYPE_RISK')",
            name="check_recommendation_category",
        ),
        sa.CheckConstraint(
            "signal_score >= 0 AND signal_score <= 100",
            name="check_recommendation_signal_score",
        ),
        sa.CheckConstraint(
            "relevance_score >= 0 AND relevance_score <= 100",
            name="check_recommendation_relevance_score",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="check_recommendation_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["signal_snapshot_id"],
            ["signal_snapshots.id"],
            name="fk_recommendations_signal_snapshot",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["technology_id"],
            ["technologies.id"],
            name="fk_recommendations_technology_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_recommendations_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "technology_id",
            "recommendation_date",
            name="uq_recommendation_user_technology_date",
        ),
    )
    op.create_index(
        "idx_recommendations_user_date",
        "recommendations",
        ["user_id", "recommendation_date", "category"],
    )

    op.create_table(
        "recommendation_history",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("technology_id", sa.UUID(), nullable=False),
        sa.Column("previous_category", sa.Text(), nullable=True),
        sa.Column("new_category", sa.Text(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["technology_id"],
            ["technologies.id"],
            name="fk_recommendation_history_technology_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_recommendation_history_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_recommendation_history_user_changed",
        "recommendation_history",
        ["user_id", "changed_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_recommendation_history_user_changed", table_name="recommendation_history")
    op.drop_table("recommendation_history")
    op.drop_index("idx_recommendations_user_date", table_name="recommendations")
    op.drop_table("recommendations")
    op.drop_index("idx_user_skills_user_status", table_name="user_skills")
    op.drop_table("user_skills")
    op.drop_table("career_profiles")
    op.drop_table("users")
