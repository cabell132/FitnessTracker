# ruff: noqa: INP001
"""Preserve fractional RPE in performed Hevy sets.

Revision ID: a5210bde78f1
Revises: 93e41a8b027c
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a5210bde78f1"
down_revision: str | None = "93e41a8b027c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Widen RPE storage without changing existing values."""
    with op.batch_alter_table("HevyAppSets") as batch:
        batch.alter_column(
            "rpe", existing_type=sa.Integer(), type_=sa.Float(), existing_nullable=True
        )


def downgrade() -> None:
    """Restore integer storage; fractional values lose precision."""
    with op.batch_alter_table("HevyAppSets") as batch:
        batch.alter_column(
            "rpe", existing_type=sa.Float(), type_=sa.Integer(), existing_nullable=True
        )
