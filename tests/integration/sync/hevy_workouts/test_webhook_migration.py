"""Webhook queue migration against an existing database connection."""

import runpy

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


def test_webhook_job_migration_preserves_queued_deliveries() -> None:
    migration = runpy.run_path("alembic/versions/7c19b31e8f42_add_hevy_webhook_jobs.py")
    engine = create_engine("sqlite://")
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        migration["upgrade"]()
        assert "HevyWebhookJob" in inspect(connection).get_table_names()
        connection.execute(
            text(
                "INSERT INTO HevyWebhookJob "
                "(workout_id, generation, status, attempts, available_at, received_at) "
                "VALUES ('workout', 1, 'pending', 0, '2026-09-27', '2026-09-27')"
            )
        )
        with pytest.raises(RuntimeError, match="Webhook jobs exist"):
            migration["downgrade"]()
