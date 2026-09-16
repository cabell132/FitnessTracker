# ruff: noqa: INP001
"""Preserve fractional RPE in canonical performed Sets."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d48a20260912"
down_revision: str | None = "c2a910202601"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Widen canonical RPE without changing existing values."""
    with op.batch_alter_table("Sets") as batch:
        batch.alter_column(
            "rpe", existing_type=sa.Integer(), type_=sa.Float(), existing_nullable=True
        )


def downgrade() -> None:
    """Refuse to truncate fractional performed evidence.

    Raises:
        RuntimeError: If canonical Sets contain fractional RPE.
    """
    count = (
        op.get_bind()
        .execute(sa.text('SELECT COUNT(*) FROM "Sets" WHERE rpe != FLOOR(rpe)'))
        .scalar_one()
    )
    if count:
        msg = "Canonical sets contain fractional RPE; reconcile before downgrade."
        raise RuntimeError(msg)
    with op.batch_alter_table("Sets") as batch:
        batch.alter_column(
            "rpe", existing_type=sa.Float(), type_=sa.Integer(), existing_nullable=True
        )
