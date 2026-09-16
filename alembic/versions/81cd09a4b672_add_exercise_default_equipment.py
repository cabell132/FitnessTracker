# ruff: noqa: INP001
"""Add an optional default equipment association to Exercise.

Revision ID: 81cd09a4b672
Revises: 6b8d24c91e03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "81cd09a4b672"
down_revision: str | None = "6b8d24c91e03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add defaults without changing existing Workout Item equipment."""
    with op.batch_alter_table("Exercise") as batch_op:
        batch_op.add_column(sa.Column("default_equipment_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_exercise_default_equipment",
            "Equipment",
            ["default_equipment_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    """Remove Exercise defaults while retaining performed equipment links."""
    with op.batch_alter_table("Exercise") as batch_op:
        batch_op.drop_constraint("fk_exercise_default_equipment", type_="foreignkey")
        batch_op.drop_column("default_equipment_id")
