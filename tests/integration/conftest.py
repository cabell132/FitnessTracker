"""Database fixtures for integration tests."""

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine

from fitness_tracker.database.store import Store


@pytest.fixture
def store() -> Iterator[Store]:
    """Create a Store backed by an in-memory SQLite database with all tables.

    Yields:
        Store: Ready-to-use store instance.
    """
    engine = create_engine("sqlite:///:memory:")
    try:
        store = Store(engine)
        store.init_db()
        yield store
    finally:
        engine.dispose()
