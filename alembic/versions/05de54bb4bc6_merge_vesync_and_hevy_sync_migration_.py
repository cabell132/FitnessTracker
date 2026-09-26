"""Merge the Hevy reconciliation and VeSync migration histories."""

revision = "05de54bb4bc6"
down_revision = ("e16a20260916", "d9b6e5a8f12c")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join the two completed migration branches."""


def downgrade() -> None:
    """Leave both migration branches at their respective heads."""
