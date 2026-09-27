"""Durable, coalesced webhook requests for the Hevy sync worker."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy.exc import IntegrityError

from fitness_tracker.database import Store
from fitness_tracker.database.models.sync import HevyWebhookJob


JobOutcome = Literal["complete", "review_required", "failed"]
MAX_ATTEMPTS = 5
DEBOUNCE = timedelta(seconds=15)


@dataclass(frozen=True)
class DueJob:
    """One delivery generation claimed by the single worker."""

    workout_id: str
    generation: int
    attempts: int


class WebhookInbox:
    """Store webhook triggers separately from Workout sync progress."""

    def __init__(self, store: Store) -> None:
        """Bind the inbox to the main fitness database.

        Args:
            store (Store): Fitness database store.
        """
        self.store = store

    def enqueue(self, workout_id: str, *, now: datetime | None = None) -> None:
        """Commit a trigger before the HTTP receiver acknowledges it.

        Args:
            workout_id (str): Hevy API Workout UUID.
            now (datetime | None): Optional clock override.

        Raises:
            IntegrityError: If a concurrent insert still conflicts after retries.
        """
        received_at = now or datetime.now(UTC)
        for attempt in range(3):
            try:
                with self.store.unit_of_work() as tx:
                    row = tx.orm.get(HevyWebhookJob, workout_id)
                    if row is None:
                        tx.orm.add(
                            HevyWebhookJob(
                                workout_id=workout_id,
                                generation=1,
                                status="pending",
                                attempts=0,
                                available_at=received_at + DEBOUNCE,
                                received_at=received_at,
                            )
                        )
                    else:
                        row.generation += 1
                        row.status = "pending"
                        row.attempts = 0
                        row.available_at = received_at + DEBOUNCE
                        row.received_at = received_at
                        row.last_error = None
            except IntegrityError:
                if attempt == 2:
                    raise
            else:
                return

    def recover_running(self, *, now: datetime | None = None) -> None:
        """Release claims left by a crashed worker after acquiring its process lock.

        Args:
            now (datetime | None): Optional clock override.
        """
        available_at = now or datetime.now(UTC)
        with self.store.unit_of_work() as tx:
            for row in tx.orm.query(HevyWebhookJob).filter_by(status="running"):
                row.status = "pending"
                row.available_at = available_at

    def next_due(self, *, now: datetime | None = None) -> DueJob | None:
        """Claim the oldest eligible Workout without holding a DB lock during sync.

        Args:
            now (datetime | None): Optional clock override.

        Returns:
            DueJob | None: Claimed job, or None when no job is due.
        """
        current = now or datetime.now(UTC)
        with self.store.unit_of_work() as tx:
            row = (
                tx.orm.query(HevyWebhookJob)
                .filter(HevyWebhookJob.status == "pending", HevyWebhookJob.available_at <= current)
                .order_by(HevyWebhookJob.available_at, HevyWebhookJob.workout_id)
                .with_for_update(skip_locked=True)
                .first()
            )
            if row is None:
                return None
            row.status = "running"
            row.attempts += 1
            return DueJob(row.workout_id, row.generation, row.attempts)

    def finish(  # noqa: PLR0913 - Optional clock makes retry scheduling deterministic in tests.
        self,
        job: DueJob,
        outcome: JobOutcome,
        *,
        error: str | None = None,
        now: datetime | None = None,
    ) -> None:
        """Record the result, retaining a newer delivery for another run.

        Args:
            job (DueJob): Claimed job generation.
            outcome (JobOutcome): Verified processing outcome.
            error (str | None): Safe operator-facing error.
            now (datetime | None): Optional clock override.
        """
        current = now or datetime.now(UTC)
        with self.store.unit_of_work() as tx:
            row = tx.orm.get(HevyWebhookJob, job.workout_id)
            if row is None or row.generation != job.generation:
                return
            row.last_error = error[:2000] if error else None
            if outcome == "complete":
                row.status = "complete"
            elif outcome == "review_required":
                row.status = "review_required"
            elif job.attempts >= MAX_ATTEMPTS:
                row.status = "failed"
            else:
                row.status = "pending"
                row.available_at = current + timedelta(minutes=min(2 ** (job.attempts - 1), 60))

    def retry(self, workout_id: str, *, now: datetime | None = None) -> bool:
        """Queue a manual retry after resolving a blocked or exhausted job.

        Args:
            workout_id (str): Hevy API Workout UUID.
            now (datetime | None): Optional clock override.

        Returns:
            bool: Whether the job existed and was requeued.
        """
        with self.store.unit_of_work() as tx:
            row = tx.orm.get(HevyWebhookJob, workout_id)
            if row is None:
                return False
            row.generation += 1
            row.status = "pending"
            row.attempts = 0
            row.available_at = now or datetime.now(UTC)
            row.last_error = None
            return True

    def status(self) -> list[dict[str, str | int | None]]:
        """List current jobs for operator inspection.

        Returns:
            list[dict[str, str | int | None]]: Current job states, newest delivery first.
        """
        with self.store.unit_of_work() as tx:
            rows = tx.orm.query(HevyWebhookJob).order_by(HevyWebhookJob.received_at.desc()).all()
            return [
                {
                    "workout_id": row.workout_id,
                    "generation": row.generation,
                    "status": row.status,
                    "attempts": row.attempts,
                    "available_at": row.available_at.isoformat(),
                    "received_at": row.received_at.isoformat(),
                    "last_error": row.last_error,
                }
                for row in rows
            ]
