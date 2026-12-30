"""remove deferred outbound-email authentication state

Revision ID: a62d8e41c9f3
Revises: f9a4c8d1e205
Create Date: 2026-12-31
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a62d8e41c9f3"
down_revision: Union[str, None] = "f9a4c8d1e205"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop the unused email-challenge flow without rewriting migration history."""
    op.drop_index(
        "idx_auth_email_challenges_user_purpose",
        table_name="auth_email_challenges",
    )
    op.drop_table("auth_email_challenges")
    op.drop_column("users", "token_version")
    op.drop_column("users", "email_verified")


def downgrade() -> None:
    """Restore the previous schema if the email-auth feature is intentionally re-enabled."""
    op.add_column(
        "users",
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.create_table(
        "auth_email_challenges",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("purpose IN ('verify_email', 'reset_password')", name="check_auth_challenge_purpose"),
        sa.CheckConstraint("attempt_count >= 0", name="check_auth_challenge_attempts"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_auth_email_challenges_user_purpose",
        "auth_email_challenges",
        ["user_id", "purpose", "created_at"],
    )
