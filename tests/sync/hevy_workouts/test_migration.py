"""Exercise the new migration against an existing pre-sync schema."""

import runpy
from pathlib import Path
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text, inspect, MetaData, Table, Column, Integer


def test_migration_preserves_rows_and_refuses_to_drop_new_evidence():
    migration = runpy.run_path(str(Path("alembic/versions/e16a20260916_hevy_workout_sync.py")))
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        metadata = MetaData()
        for name in ("HevyAppSets", "Sets", "Concept2ResultSet"):
            table = Table(name, metadata, Column("id", Integer, primary_key=True))
            table.create(connection)
            connection.execute(table.insert().values(id=1))
        with Operations.context(MigrationContext.configure(connection)):
            migration["upgrade"]()
            assert connection.execute(text('SELECT id, completed_at FROM "Sets"')).one() == (
                1,
                None,
            )
            connection.execute(
                text('UPDATE "Sets" SET completed_at = :finish'), {"finish": "2026-01-01 08:00:00"}
            )
            with pytest.raises(RuntimeError, match="Sync evidence exists"):
                migration["downgrade"]()
            assert "HevyWorkoutSyncState" in inspect(connection).get_table_names()
            connection.execute(text('UPDATE "Sets" SET completed_at = NULL'))
            migration["downgrade"]()
            assert connection.execute(text('SELECT id FROM "Sets"')).scalar() == 1
