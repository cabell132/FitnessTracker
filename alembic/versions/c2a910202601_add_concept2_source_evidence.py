# ruff: noqa: INP001
"""Add Concept2 source evidence and preserve fractional tracker durations.

Revision ID: c2a910202601
Revises: a5210bde78f1
"""

import sqlalchemy as sa
from alembic import op

revision = "c2a910202601"
down_revision = "a5210bde78f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create source tables without seeding inventory or importing live results."""
    op.create_table(
        "Concept2Monitor",
        sa.Column("serial_number", sa.String(), primary_key=True),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("Equipment.id", ondelete="RESTRICT")),
    )
    _create_results()
    _create_sets()
    with op.batch_alter_table("Sets") as batch:
        batch.alter_column(
            "duration_seconds",
            existing_type=sa.Integer(),
            type_=sa.Numeric(12, 3),
            existing_nullable=True,
        )


def _create_results() -> None:
    op.create_table(
        "Concept2Result",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_user_id", sa.BigInteger(), nullable=False),
        sa.Column("source_result_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "monitor_serial_number",
            sa.String(),
            sa.ForeignKey("Concept2Monitor.serial_number", ondelete="RESTRICT"),
        ),
        sa.Column("exercise_id", sa.Integer(), sa.ForeignKey("Exercise.id", ondelete="RESTRICT")),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("Equipment.id", ondelete="RESTRICT")),
        sa.Column("machine_type", sa.String(), nullable=False),
        sa.Column("workout_type", sa.String(), nullable=False),
        sa.Column("ended_at_local", sa.DateTime(), nullable=False),
        sa.Column("timezone_name", sa.String()),
        sa.Column("ended_at_utc", sa.DateTime(timezone=True)),
        sa.Column("distance_meters", sa.Integer(), nullable=False),
        sa.Column("duration_tenths", sa.Integer(), nullable=False),
        sa.Column("drag_factor", sa.Integer()),
        sa.Column("raw_result", sa.JSON(), nullable=False),
        sa.Column("raw_strokes", sa.JSON(none_as_null=True)),
        sa.Column("stroke_fetch_state", sa.String(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_user_id", "source_result_id", name="uq_concept2_source_result"),
        sa.CheckConstraint(
            "distance_meters >= 0 AND duration_tenths >= 0", name="ck_concept2_result_work"
        ),
        sa.CheckConstraint("drag_factor IS NULL OR drag_factor >= 0", name="ck_concept2_drag"),
        sa.CheckConstraint(
            "(stroke_fetch_state = 'available' AND raw_strokes IS NOT NULL) OR (stroke_fetch_state IN ('pending', 'unavailable') AND raw_strokes IS NULL)",
            name="ck_concept2_strokes",
        ),
    )
    for column in ("monitor_serial_number", "exercise_id", "equipment_id", "ended_at_utc"):
        op.create_index(f"ix_Concept2Result_{column}", "Concept2Result", [column])


def _create_sets() -> None:
    op.create_table(
        "Concept2ResultSet",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "result_id",
            sa.Integer(),
            sa.ForeignKey("Concept2Result.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "tracker_set_id",
            sa.Integer(),
            sa.ForeignKey("Sets.id", ondelete="RESTRICT"),
            unique=True,
        ),
        sa.Column("distance_meters", sa.Integer(), nullable=False),
        sa.Column("duration_tenths", sa.Integer(), nullable=False),
        sa.Column("rest_duration_tenths", sa.Integer()),
        sa.Column(
            "measurements_authoritative", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.UniqueConstraint("result_id", "position", name="uq_concept2_result_position"),
        sa.CheckConstraint(
            "position >= 0 AND distance_meters >= 0 AND duration_tenths >= 0",
            name="ck_concept2_set_work",
        ),
        sa.CheckConstraint(
            "rest_duration_tenths IS NULL OR rest_duration_tenths >= 0", name="ck_concept2_set_rest"
        ),
    )


def downgrade() -> None:
    """Refuse lossy rollback; only remove empty source tables with integral durations.

    Raises:
        RuntimeError: If source evidence or fractional durations would be lost.
    """
    connection = op.get_bind()
    for table in ("Concept2ResultSet", "Concept2Result", "Concept2Monitor"):
        if connection.execute(
            sa.select(sa.literal(1)).select_from(sa.table(table)).limit(1)
        ).first():
            msg = "Concept2 tables contain evidence; export and review before rollback."
            raise RuntimeError(msg)
    fractional = connection.execute(
        sa.text(
            'SELECT 1 FROM "Sets" WHERE duration_seconds != CAST(duration_seconds AS INTEGER) LIMIT 1'
        )
    ).first()
    if fractional:
        msg = "Fractional durations would be lost; rollback refused."
        raise RuntimeError(msg)
    op.drop_table("Concept2ResultSet")
    op.drop_table("Concept2Result")
    op.drop_table("Concept2Monitor")
    with op.batch_alter_table("Sets") as batch:
        batch.alter_column(
            "duration_seconds",
            existing_type=sa.Numeric(12, 3),
            type_=sa.Integer(),
            existing_nullable=True,
        )
