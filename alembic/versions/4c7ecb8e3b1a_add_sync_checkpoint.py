# ruff: noqa: INP001
"""Add sync checkpoint.

Revision ID: 4c7ecb8e3b1a
Revises: e3b50fba4d21
Create Date: 2026-05-27 15:30:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "4c7ecb8e3b1a"
down_revision: str | None = "e3b50fba4d21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the SyncCheckpoint table."""
    op.create_table(
        "SyncCheckpoint",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("source_watermark_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("overlap_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("key"),
    )
    op.alter_column("SyncCheckpoint", "overlap_seconds", server_default=None)
    op.alter_column("SyncCheckpoint", "updated_at", server_default=None)


def downgrade() -> None:
    """Drop the SyncCheckpoint table."""
    op.drop_table("SyncCheckpoint")
