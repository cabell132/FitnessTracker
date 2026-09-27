"""Queue Hevy webhook deliveries until the sync worker verifies completion."""

from alembic import op
import sqlalchemy as sa

revision = "7c19b31e8f42"
down_revision = "05de54bb4bc6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the durable per-Workout webhook inbox."""
    op.create_table(
        "HevyWebhookJob",
        sa.Column("workout_id", sa.String(), primary_key=True),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.String()),
    )
    op.create_index("ix_hevy_webhook_job_due", "HevyWebhookJob", ["status", "available_at"])


def downgrade() -> None:
    """Remove only an empty inbox.

    Raises:
        RuntimeError: If pending or historical delivery evidence exists.
    """
    jobs = sa.table("HevyWebhookJob", sa.column("workout_id"))
    if op.get_bind().execute(sa.select(sa.func.count()).select_from(jobs)).scalar():
        message = "Webhook jobs exist; export and reconcile before downgrade."
        raise RuntimeError(message)
    op.drop_index("ix_hevy_webhook_job_due", table_name="HevyWebhookJob")
    op.drop_table("HevyWebhookJob")
