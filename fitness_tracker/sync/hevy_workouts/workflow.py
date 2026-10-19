"""Own the full agent sync sequence and retain retries after import checkpoints advance."""

from datetime import UTC, timedelta
from pathlib import Path
from typing import Any
import json

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from fitness_tracker.apis.exceptions import APIError
from fitness_tracker.database.uow.errors import HevyAppPersistenceError

from fitness_tracker.apis.hevy_app.types import (
    UpdatedWorkout,
    DeletedWorkout,
    Workout as HevyWorkout,
)
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.database.models.sync import HevyWorkoutSyncState, SyncCheckpoint
from fitness_tracker.database.models.hevy_app import HevyAppExercise
from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync.adapters.database_checkpoint_store import advance_checkpoint
from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder, DropboxHealthExports
from fitness_tracker.sync_review.hevy_to_true_coach_result import (
    HevyToTrueCoachResultReviewService,
    HevyToTrueCoachResultReviewError,
    HevyToTrueCoachResultApplyError,
)
from fitness_tracker.sync.hevy_workouts.importing import (
    persist_workout,
    verify_workout,
    verify_snapshot,
    delete_source_workout,
)
from fitness_tracker.sync.hevy_workouts.evidence import (
    SyncDecisions,
    ReviewNeededError,
    _WorkoutRun,
    fingerprint,
    write,
    summary,
)
from fitness_tracker.sync.hevy_workouts.events import (
    fetch_events,
    _events_without_deleted_updates,
    _event_timestamp,
)
from fitness_tracker.sync.hevy_workouts.results import ResultSync
from fitness_tracker.sync.hevy_workouts.progress import SyncProgress, SyncStatus
from fitness_tracker.sync.hevy_workouts.concept2 import Concept2Reconciliation


class HevyWorkoutSync:
    """Discover, import, reconcile, review, apply, and verify through one resumable operation."""

    def __init__(self, deps: SyncDeps, output_root: Path = Path("reports")) -> None:
        """Wire existing concrete platform clients and the durable progress store.

        Args:
            deps (SyncDeps): Concrete platform clients and database.
            output_root (Path): Root directory for review artifacts.
        """
        self.deps = deps
        self.store = deps.store
        self.root = output_root
        self.progress = SyncProgress(deps.store)
        self.events = []
        self.checkpoint_before: str | None = None
        self.review = HevyToTrueCoachResultReviewService(
            store=deps.store,
            output_root=output_root,
            workout_reader=deps.result_workout_reader,
            cardio_graphs=CardioGraphBuilder(DropboxHealthExports(deps.dbx).read_day),
        )

    write = staticmethod(write)
    summary = staticmethod(summary)

    def refresh_truecoach(self, source: HevyWorkout) -> None:
        """Refresh and attach the identified True Coach prescription.

        Args:
            source (HevyWorkout): Fresh public Hevy Workout.
        """
        ResultSync(self.deps, self.review, self.fetch).refresh_truecoach(source)

    def verify_truecoach(self, request: dict[str, Any]) -> None:
        """Verify affected results and Workout completion after applying.

        Args:
            request (dict[str, Any]): Exact applied True Coach request.
        """
        ResultSync(self.deps, self.review, self.fetch).verify_truecoach(request)

    def run(
        self,
        workout_id: str | None = None,
        *,
        decisions_path: Path | None = None,
        review_only: bool = False,
    ) -> dict[str, Any]:
        """Resume pending work and discover updates, or process one explicitly selected Workout.

        Args:
            workout_id (str | None): Hevy API Workout UUID.
            decisions_path (Path | None): Optional source-bound decisions file.
            review_only (bool): Prepare evidence without remote writes.

        Returns:
            dict[str, Any]: Verified outcome and artifact references.

        Raises:
            RuntimeError: If evidence is missing, inconsistent, or requires review.
            ValueError: If evidence is missing, inconsistent, or requires review.
        """
        if workout_id:
            self.directory(workout_id)
        if decisions_path and not workout_id:
            msg = "A decisions file requires a specific Workout ID"
            raise ValueError(msg)
        # One process owns remote mutations; PostgreSQL lock survives internal commits.
        with self.store.unit_of_work() as lock:
            if (
                lock.orm.get_bind().dialect.name == "postgresql"
                and not lock.orm.execute(
                    text("SELECT pg_try_advisory_xact_lock(20260916, 1)")
                ).scalar()
            ):
                msg = "Another Hevy sync is running; retry later"
                raise RuntimeError(msg)
            discovery_error = None
            if workout_id:
                ids = [workout_id]
            else:
                try:
                    self.discover()
                except (
                    APIError,
                    SQLAlchemyError,
                    ValueError,
                    RuntimeError,
                    OSError,
                    HevyAppPersistenceError,
                ) as error:
                    discovery_error = str(error)
                ids = self.progress.pending()
            outcomes = [
                self._run_one(selected, decisions_path=decisions_path, review_only=review_only)
                for selected in ids
            ]
            return {
                "ok": discovery_error is None
                and all(o["status"] in {"complete", "review_ready"} for o in outcomes),
                "discovery_error": discovery_error,
                "workouts": outcomes,
                "checkpoint": self._checkpoint_report(),
            }

    def _checkpoint_report(self) -> dict[str, Any]:
        with self.store.unit_of_work() as tx:
            row = tx.orm.get(SyncCheckpoint, "hevy.workout_events")
            after = row.source_watermark_at if row else None
            if after is not None and after.tzinfo is None:
                after = after.replace(tzinfo=UTC)
            return {
                "before": self.checkpoint_before or (after.isoformat() if after else None),
                "after": after.isoformat() if after else None,
                "overlap_seconds": row.overlap_seconds if row else None,
            }

    def _run_one(
        self, selected: str, *, decisions_path: Path | None, review_only: bool
    ) -> dict[str, Any]:
        try:
            return self.sync_one(selected, decisions_path=decisions_path, review_only=review_only)
        except (
            APIError,
            SQLAlchemyError,
            ValueError,
            RuntimeError,
            OSError,
            HevyAppPersistenceError,
            HevyToTrueCoachResultReviewError,
            HevyToTrueCoachResultApplyError,
        ) as error:
            state = self.progress.get(selected)
            status: SyncStatus = (
                "review_required" if isinstance(error, ReviewNeededError) else "failed"
            )
            self.progress.save(selected, status=status, error=str(error))
            return {
                "workout_id": selected,
                "status": status,
                "stage": state.get("stage", "import"),
                "error": str(error),
                "directory": str(self.directory(selected)),
            }

    def directory(self, workout_id: str) -> Path:
        """Return the existing per-Workout review location.

        Args:
            workout_id (str): Hevy API Workout UUID.

        Returns:
            Path: Result of the operation.

        Raises:
            ValueError: If evidence is missing, inconsistent, or requires review.
        """
        if Path(workout_id).name != workout_id or workout_id in {".", ".."}:
            msg = "Invalid Hevy Workout ID"
            raise ValueError(msg)
        directory = self.root / "sync-review" / "hevy-to-truecoach-results" / workout_id
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def discover(self) -> list[str]:
        """Import every event oldest first, registering downstream work transactionally.

        Returns:
            list[str]: Result of the operation.

        Raises:
            ReviewNeededError: If evidence is missing, inconsistent, or requires review.
        """
        with self.store.unit_of_work() as tx:
            checkpoint = tx.orm.get(SyncCheckpoint, "hevy.workout_events")
            if checkpoint is None:
                msg = "Hevy checkpoint is missing; establish the seed/window with Cameron"
                raise ReviewNeededError(msg)
            value = checkpoint.source_watermark_at
            value = value.replace(tzinfo=UTC) if value.tzinfo is None else value
            self.checkpoint_before = value.isoformat()
            overlap = checkpoint.overlap_seconds
            since = value - timedelta(seconds=overlap)
        self.events = _events_without_deleted_updates(fetch_events(self.deps.hevy.workouts, since))
        selected = []
        for event in self.events:
            if isinstance(event, UpdatedWorkout):
                self._import_event(event, overlap)
                if self.progress.get(event.workout.id)["status"] != "complete":
                    selected.append(event.workout.id)
            else:
                self._delete_event(event, overlap)
        return selected

    def _import_event(self, event: UpdatedWorkout, overlap: int) -> None:
        source, rich = self.fetch(event.workout.id)
        self.write(self.directory(source.id) / "hevy-discovered.json", rich.model_dump(mode="json"))
        with self.store.unit_of_work() as tx:
            persist_workout(tx, source, rich)
            verify_snapshot(tx, source, rich)
            row = tx.orm.get(HevyWorkoutSyncState, source.id)
            version = fingerprint(rich)
            if row is None:
                row = HevyWorkoutSyncState(
                    workout_id=source.id,
                    source_version=version,
                    status="pending",
                    stage="concept2",
                    evidence={},
                    decisions={},
                )
                tx.orm.add(row)
            elif row.source_version != version:
                row.source_version, row.status, row.stage = version, "pending", "concept2"
                row.decisions = {}
            advance_checkpoint(
                tx,
                key="hevy.workout_events",
                value=_event_timestamp(event),
                overlap_seconds=overlap,
            )
        verify_workout(self.store, source, rich)

    def _delete_event(self, event: DeletedWorkout, overlap: int) -> None:
        self.write(self.directory(event.id) / "hevy-deleted.json", event.model_dump(mode="json"))
        with self.store.unit_of_work() as tx:
            delete_source_workout(tx, event.id)
            state = tx.orm.get(HevyWorkoutSyncState, event.id)
            if state:
                state.status, state.stage = "complete", "deleted"
            advance_checkpoint(
                tx,
                key="hevy.workout_events",
                value=_event_timestamp(event),
                overlap_seconds=overlap,
            )

    def fetch(self, workout_id: str) -> tuple[HevyWorkout, WebWorkout]:
        """Read current public and rich snapshots; never substitute a stale cache.

        Args:
            workout_id (str): Hevy API Workout UUID.

        Returns:
            tuple[HevyWorkout, WebWorkout]: Result of the operation.

        Raises:
            ValueError: If evidence is missing, inconsistent, or requires review.
        """
        source = self.deps.hevy.workouts.get_workout(workout_id)
        if source is None:
            msg = "Hevy Workout could not be fetched"
            raise ValueError(msg)
        if self.deps.result_workout_reader is None:
            msg = "Hevy web metadata reader is required"
            raise ValueError(msg)
        rich = self.deps.result_workout_reader(workout_id)
        for exercise in source.exercises:
            with self.store.unit_of_work() as tx:
                if tx.orm.get(HevyAppExercise, exercise.exercise_template_id) is None:
                    template = self.deps.hevy.exercises.get_template(exercise.exercise_template_id)
                    if template is None:
                        msg = "Hevy exercise template could not be fetched"
                        raise ValueError(msg)
                    tx.hevy.add_exercise(template)
        return source, rich

    def sync_one(
        self, workout_id: str, *, decisions_path: Path | None = None, review_only: bool = False
    ) -> dict[str, Any]:
        """Resume one Workout through verified import, reconciliation, review and apply.

        Args:
            workout_id (str): Hevy API Workout UUID.
            decisions_path (Path | None): Optional source-bound decisions file.
            review_only (bool): Prepare evidence without remote writes.

        Returns:
            dict[str, Any]: Verified outcome and artifact references.
        """
        run = self._begin(
            workout_id, decisions_path, reset_decisions=review_only and decisions_path is None
        )
        Concept2Reconciliation(self.deps, self.fetch).reconcile(run, review_only=review_only)
        results = ResultSync(self.deps, self.review, self.fetch)
        bundle, plan = results.prepare(run)
        if review_only:
            self.progress.save(workout_id, status="review_ready")
            return {
                "workout_id": workout_id,
                "status": "review_ready",
                "directory": str(run.directory),
            }
        return results.apply(run, bundle, plan)

    def _begin(
        self, workout_id: str, decisions_path: Path | None, *, reset_decisions: bool = False
    ) -> _WorkoutRun:
        directory = self.directory(workout_id)
        source, rich = self.fetch(workout_id)
        version = fingerprint(rich)
        previous = self.progress.get(workout_id)
        saved = (
            previous.get("decisions", {})
            if previous.get("source_version") == version and not reset_decisions
            else {}
        )
        decisions = (
            SyncDecisions.model_validate(json.loads(decisions_path.read_text()))
            if decisions_path
            else SyncDecisions(source_fingerprint=version, **saved)
        )
        if decisions.source_fingerprint != version:
            msg = "Source changed since decisions were reviewed; regenerate the review"
            raise ReviewNeededError(msg)
        evidence = previous.get("evidence", {}) if previous.get("source_version") == version else {}
        self.progress.save(
            workout_id,
            source_version=version,
            stage="import",
            status="pending",
            error=None,
            decisions=decisions.model_dump(exclude={"source_fingerprint"}),
            evidence=evidence,
        )
        self.write(directory / "hevy-before.json", rich.model_dump(mode="json"))
        with self.store.unit_of_work() as tx:
            persist_workout(tx, source, rich)
            verify_snapshot(tx, source, rich)
        evidence["database"] = verify_workout(self.store, source, rich)
        self.progress.save(workout_id, stage="concept2", evidence=evidence)
        return _WorkoutRun(workout_id, directory, source, rich, decisions, evidence)
