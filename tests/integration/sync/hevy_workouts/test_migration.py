"""Exercise the new migration against an existing pre-sync schema."""

import runpy
from pathlib import Path
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import (
    create_engine,
    text,
    inspect,
    MetaData,
    Table,
    Column,
    Integer,
    String,
    DateTime,
)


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


@pytest.mark.parametrize("existing_type", ["TIMESTAMP", "TEXT"])
def test_upgrade_checks_preexisting_hevy_metadata(existing_type):
    migration = runpy.run_path("alembic/versions/e16a20260916_hevy_workout_sync.py")
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE "Sets" (id INTEGER PRIMARY KEY)'))
        connection.execute(text('CREATE TABLE "Concept2ResultSet" (id INTEGER PRIMARY KEY)'))
        metadata = MetaData()
        table = Table(
            "HevyAppSets",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("source_set_id", String),
            Column("completed_at", DateTime if existing_type == "TIMESTAMP" else String),
        )
        table.create(connection)
        connection.execute(table.insert().values(id=1, source_set_id="preserve-me"))
        with Operations.context(MigrationContext.configure(connection)):
            if existing_type == "TEXT":
                with pytest.raises(RuntimeError, match="incompatible"):
                    migration["upgrade"]()
            else:
                migration["upgrade"]()
                assert (
                    connection.execute(text('SELECT source_set_id FROM "HevyAppSets"')).scalar()
                    == "preserve-me"
                )
                assert "HevyWorkoutSyncState" in inspect(connection).get_table_names()


def test_autogeneration_preserves_known_unmanaged_schema():
    from alembic.autogenerate import compare_metadata
    from fitness_tracker.database.migration_scope import include_migration_object

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE "BodyRegion" (id INTEGER PRIMARY KEY)'))
        connection.execute(
            text('CREATE TABLE "HevyAppWorkout" (id INTEGER PRIMARY KEY, web_payload JSON)')
        )
        connection.execute(text('CREATE TABLE "ObsoleteManagedTable" (id INTEGER PRIMARY KEY)'))
        expected = MetaData()
        Table("HevyAppWorkout", expected, Column("id", Integer, primary_key=True, nullable=True))
        differences = compare_metadata(
            MigrationContext.configure(
                connection, opts={"include_object": include_migration_object}
            ),
            expected,
        )
        assert [(change[0], change[1].name) for change in differences] == [
            ("remove_table", "ObsoleteManagedTable")
        ]
