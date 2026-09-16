# ruff: noqa: INP001
"""Add equipment and an optional Workout Item association.

Revision ID: 6b8d24c91e03
Revises: 4c7ecb8e3b1a
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6b8d24c91e03"
down_revision: str | None = "4c7ecb8e3b1a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create equipment without assigning any existing performances."""
    op.create_table(
        "Equipment",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("loading_type", sa.String(), nullable=False),
        sa.Column("base_weight_kg", sa.Numeric(12, 3), nullable=True),
        sa.Column("logged_weight_includes_base", sa.Boolean(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("WorkoutItem") as batch_op:
        batch_op.add_column(sa.Column("equipment_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_workout_item_equipment",
            "Equipment",
            ["equipment_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    """Remove equipment associations and the equipment table."""
    with op.batch_alter_table("WorkoutItem") as batch_op:
        batch_op.drop_constraint("fk_workout_item_equipment", type_="foreignkey")
        batch_op.drop_column("equipment_id")
    op.drop_table("Equipment")
