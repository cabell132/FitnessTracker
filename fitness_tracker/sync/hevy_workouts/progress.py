"""Durable per-Workout progress separate from source event checkpoints."""

from typing import Any, Literal, TypedDict, Unpack
from fitness_tracker.database import Store
from fitness_tracker.database.models.sync import HevyWorkoutSyncState


SyncStatus = Literal["pending", "review_ready", "review_required", "failed", "complete"]
SyncStage = Literal[
    "import",
    "concept2",
    "hevy_corrections",
    "review",
    "apply",
    "attachments",
    "verify",
    "complete",
    "deleted",
]


class ProgressChanges(TypedDict, total=False):
    """Allowed durable updates; source checkpoints remain a separate concern."""

    source_version: str
    status: SyncStatus
    stage: SyncStage
    evidence: dict[str, Any]
    decisions: dict[str, Any]
    error: str | None


class SyncProgress:
    """Keep resumable progress and reviewed decisions across processes and failures."""

    def __init__(self, store: Store) -> None:
        """Bind durable progress to the configured main store.

        Args:
            store (Store): Configured main database.
        """
        self.store = store

    def pending(self) -> list[str]:
        """Return imported Workouts still needing downstream work.

        Returns:
            list[str]: Result of the operation.
        """
        with self.store.unit_of_work() as tx:
            return [
                row.workout_id
                for row in tx.orm.query(HevyWorkoutSyncState)
                .filter(HevyWorkoutSyncState.status != "complete")
                .all()
            ]

    def get(self, workout_id: str) -> dict[str, Any]:
        """Read detached serializable state.

        Args:
            workout_id (str): Hevy API Workout UUID.

        Returns:
            dict[str, Any]: Result of the operation.
        """
        with self.store.unit_of_work() as tx:
            row = tx.orm.get(HevyWorkoutSyncState, workout_id)
            if row is None:
                return {}
            return {
                key: getattr(row, key)
                for key in (
                    "workout_id",
                    "source_version",
                    "status",
                    "stage",
                    "evidence",
                    "decisions",
                    "error",
                )
            }

    def save(self, workout_id: str, **changes: Unpack[ProgressChanges]) -> None:
        """Commit one progress update without affecting the import checkpoint.

        Args:
            workout_id (str): Hevy API Workout UUID.
            **changes (Unpack[ProgressChanges]): Progress fields to persist.
        """
        with self.store.unit_of_work() as tx:
            row = tx.orm.get(HevyWorkoutSyncState, workout_id)
            if row is None:
                row = HevyWorkoutSyncState(
                    workout_id=workout_id, source_version="", evidence={}, decisions={}
                )
                tx.orm.add(row)
            for key, value in changes.items():
                setattr(row, key, value)
