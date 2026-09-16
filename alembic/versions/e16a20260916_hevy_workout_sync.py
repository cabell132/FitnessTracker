"""Persist resumable Hevy sync and authoritative Set completion evidence."""

# ruff: noqa: INP001 - Alembic discovers scripts outside a Python package.

from alembic import op
import sqlalchemy as sa

revision = "e16a20260916"
down_revision = "d48a20260912"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add progress and evidence without changing existing measurements."""
    _ensure_hevy_metadata()
    op.create_table(
        "HevyWorkoutSyncState",
        sa.Column("workout_id", sa.String(), primary_key=True),
        sa.Column("source_version", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("stage", sa.String(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("decisions", sa.JSON(), nullable=False),
        sa.Column("error", sa.String()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.add_column("Sets", sa.Column("completed_at", sa.DateTime(timezone=True)))
    op.add_column("Sets", sa.Column("completion_source", sa.String()))
    op.add_column("Concept2ResultSet", sa.Column("original_hevy_distance_meters", sa.Integer()))


def downgrade() -> None:
    """Refuse to discard durable sync or completion evidence.

    Raises:
        RuntimeError: If a downgrade would discard recorded sync evidence.
    """
    connection = op.get_bind()
    for name, columns in (
        ("HevyWorkoutSyncState", ()),
        ("Sets", ("completed_at",)),
        ("HevyAppSets", ("completed_at", "source_set_id")),
        ("Concept2ResultSet", ("original_hevy_distance_meters",)),
    ):
        table = sa.table(name, *(sa.column(column) for column in columns))
        query = sa.select(sa.func.count()).select_from(table)
        if columns:
            query = query.where(sa.or_(*(table.c[column].is_not(None) for column in columns)))
        if connection.execute(query).scalar():
            msg = "Sync evidence exists; export and reconcile before downgrade."
            raise RuntimeError(msg)
    op.drop_column("Concept2ResultSet", "original_hevy_distance_meters")
    op.drop_column("Sets", "completion_source")
    op.drop_column("Sets", "completed_at")
    op.drop_column("HevyAppSets", "completed_at")
    op.drop_column("HevyAppSets", "source_set_id")
    op.drop_table("HevyWorkoutSyncState")


def _ensure_hevy_metadata() -> None:
    # These columns were deployed before this database acquired Alembic history.
    bind = op.get_bind()
    existing = {column["name"]: column for column in sa.inspect(bind).get_columns("HevyAppSets")}
    for column in (
        sa.Column("source_set_id", sa.String()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    ):
        saved = existing.get(column.name)
        if saved is None:
            op.add_column("HevyAppSets", column)
        elif (
            saved["type"].compile(dialect=bind.dialect) != column.type.compile(dialect=bind.dialect)
            or not saved["nullable"]
        ):
            msg = f"HevyAppSets.{column.name} has an incompatible existing definition"
            raise RuntimeError(msg)
