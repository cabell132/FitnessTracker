"""Public entrypoints for platform synchronization."""

from __future__ import annotations

from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync._run import SyncRunResult
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fitness_tracker.sync._service import SyncService

__all__ = ["SyncDeps", "SyncRunResult", "SyncService"]


def __getattr__(name: str) -> type[SyncService]:
    """Load orchestration lazily so planners can import sync parsers independently.

    Args:
        name (str): Requested public export.

    Returns:
        type[SyncService]: Concrete orchestration service class.

    Raises:
        AttributeError: If the requested export is unknown.
    """
    if name == "SyncService":
        from fitness_tracker.sync._service import SyncService  # noqa: PLC0415 - break planner/service cycle

        return SyncService
    raise AttributeError(name)
