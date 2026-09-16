# ruff: noqa: INP001
"""Add compatible equipment choices independently of defaults and usage.

Revision ID: 93e41a8b027c
Revises: 81cd09a4b672
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "93e41a8b027c"
down_revision: str | None = "81cd09a4b672"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the association table without selecting defaults or equipment."""
    op.create_table(
        "ExerciseEquipment",
        sa.Column("exercise_id", sa.Integer(), nullable=False),
        sa.Column("equipment_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["exercise_id"], ["Exercise.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["equipment_id"], ["Equipment.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("exercise_id", "equipment_id"),
    )


def downgrade() -> None:
    """Remove compatibility choices, preserving defaults and performed usage."""
    op.drop_table("ExerciseEquipment")
