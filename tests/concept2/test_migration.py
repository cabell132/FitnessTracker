"""Exercise the new migration independently of unverified legacy history."""

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


def migration():
    path = Path("alembic/versions/c2a910202601_add_concept2_source_evidence.py")
    spec = importlib.util.spec_from_file_location("concept2_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def legacy_database():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        for name in ("Exercise", "Equipment"):
            connection.execute(text(f'CREATE TABLE "{name}" (id INTEGER PRIMARY KEY)'))
        connection.execute(
            text('CREATE TABLE "Sets" (id INTEGER PRIMARY KEY, duration_seconds INTEGER)')
        )
        connection.execute(text('INSERT INTO "Sets" VALUES (1, 98)'))
    return engine


def test_migration_preserves_existing_duration_and_supports_safe_empty_rollback():
    engine = legacy_database()
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        migration().upgrade()
        assert "Concept2Result" in inspect(connection).get_table_names()
        assert connection.execute(text('SELECT duration_seconds FROM "Sets"')).scalar() == 98
        migration().downgrade()
        assert "Concept2Result" not in inspect(connection).get_table_names()
    engine.dispose()


def test_migration_refuses_to_truncate_fractional_duration():
    engine = legacy_database()
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        migration().upgrade()
        connection.execute(text('UPDATE "Sets" SET duration_seconds = 97.7'))
        with pytest.raises(RuntimeError, match="Fractional"):
            migration().downgrade()
        assert "Concept2Result" in inspect(connection).get_table_names()
    engine.dispose()
