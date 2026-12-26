"""add optional display name to user accounts

Revision ID: d7c64fa1920b
Revises: c5a71f9d2e40
Create Date: 2026-12-27
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d7c64fa1920b"
down_revision: Union[str, None] = "c5a71f9d2e40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("display_name", sa.Text(), nullable=True))
    op.execute(
        "UPDATE users "
        "SET display_name = split_part(email, '@', 1) "
        "WHERE display_name IS NULL"
    )


def downgrade() -> None:
    op.drop_column("users", "display_name")
