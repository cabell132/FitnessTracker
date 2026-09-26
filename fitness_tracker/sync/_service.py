"""Intent-named service facade for all sync operations.

Callers use :class:`SyncService` instead of accessing directional syncers
directly.  The service hides which API endpoints are called, in what order,
and how cascades work (e.g. Hevy → Tracker triggers Hevy → True Coach).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import TypedDict
from sqlalchemy.exc import SQLAlchemyError

from fitness_tracker.apis.exceptions import APIError
from fitness_tracker.sync.concept2_tracker import Concept2SyncService
from fitness_tracker.apis.hevy_app.types import DeletedWorkout, Routine, UpdatedWorkout
from fitness_tracker.apis.true_coach.types import WorkoutResponse
from fitness_tracker.database.models.true_coach import TrueCoachWorkout
from logs import WideEvent

from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync.hevy_workouts.workflow import HevyWorkoutSync
from fitness_tracker.sync._run import RoutineReplacementStatus, SyncRunResult
from fitness_tracker.sync.adapters.database_checkpoint_store import (
    DEFAULT_OVERLAP_SECONDS,
)
from fitness_tracker.sync.adapters.file_checkpoint_store import HEVY_WORKOUT_EVENTS_CHECKPOINT_KEY
from fitness_tracker.sync.adapters.hevy_routine_writer import HevyRoutineWriterAdapter
from fitness_tracker.sync.adapters.true_coach_workout_item_writer import (
    TrueCoachWorkoutItemWriterAdapter,
)
from fitness_tracker.sync.apple_health_tracker.sync import AppleHealthToFitnessTrackerSyncronizer
from fitness_tracker.sync.hevy_tracker.sync import HevyToFitnessTrackerSyncronizer
from fitness_tracker.sync.tracker_hevy.sync import TrackerToHevySyncronizer
from fitness_tracker.sync.tracker_true_coach.sync import TrackerToTrueCoachSyncronizer
from fitness_tracker.sync.true_coach_tracker.sync import TrueCoachToFitnessTrackerSyncronizer
from fitness_tracker.sync.vesync import sync_vesync_weigh_ins
from fitness_tracker.sync_review.hevy_to_true_coach_result_workflow import (
    HevyToTrueCoachResultSyncWorkflow,
)
from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder, DropboxHealthExports
from fitness_tracker.sync_review.true_coach_to_hevy import (
    ApplyResult,
    RoutineReplacementBatchMutation,
    RoutineReplacementBatchResult,
    RoutineReplacementBatchWorkflow,
    SyncApplyError,
    TrueCoachToHevyReviewService,
)

type FullSyncResult = tuple[
    list[UpdatedWorkout | DeletedWorkout],
    RoutineReplacementBatchResult,
    list[TrueCoachWorkout],
]


class Concept2RunFields(TypedDict):
    """Optional source status included in the full sync report."""

    concept2_status: str
    concept2_imported: int
    concept2_updated: int
    concept2_unchanged: int
    concept2_error: str | None


class SyncService:
    """Intent-named methods replace direction-named attributes.

    Each public method maps to a business-level sync operation.  The
    internal syncer wiring, cascade ordering, and checkpoint management
    are implementation details hidden from callers.
    """

    def __init__(self, deps: SyncDeps) -> None:
        """Wire internal syncers from a dependency bundle.

        Args:
            deps (SyncDeps): All external dependencies needed by the service.
        """
        self._deps = deps
        self._store = deps.store

        # --- internal syncers (callers never see these) ---
        self._hevy_to_tracker = HevyToFitnessTrackerSyncronizer(
            store=deps.store,
            source=deps.hevy,
            llm=deps.llm,
        )
        self._true_coach_workout_item_writer = TrueCoachWorkoutItemWriterAdapter(deps.true_coach)
        self._hevy_result_sync_workflow = HevyToTrueCoachResultSyncWorkflow(
            store=deps.store,
            workout_reader=deps.result_workout_reader,
            cardio_graphs=CardioGraphBuilder(DropboxHealthExports(deps.dbx).read_day),
        )
        self._routine_replacement_batch = RoutineReplacementBatchWorkflow(
            store=deps.store,
            output_root=deps.routine_review_output_root,
        )
        self._routine_creation_review = TrueCoachToHevyReviewService(
            store=deps.store,
            output_root=deps.routine_review_output_root,
        )
        self._tc_to_tracker = TrueCoachToFitnessTrackerSyncronizer(
            store=deps.store,
            source=deps.true_coach,
        )
        self._tracker_to_hevy = TrackerToHevySyncronizer(
            store=deps.store,
            source=deps.true_coach,
            target=deps.hevy,
            llm=deps.llm,
        )
        self._ah_to_tracker = AppleHealthToFitnessTrackerSyncronizer(
            store=deps.store,
            source=deps.dbx,
        )
        self._tracker_to_tc = TrackerToTrueCoachSyncronizer(
            store=deps.store,
            target=deps.true_coach,
        )

    def _execute_full_sync(
        self,
        ts: datetime,
    ) -> FullSyncResult:
        """Run ordered platform steps and return counts inputs for :class:`SyncRunResult`.

        Args:
            ts (datetime): Wall time used for due-workout evaluation.

        Returns:
            FullSyncResult: Hevy events, Routine replacement batch result,
            and due True Coach workouts.
        """
        checkpoints = self._deps.checkpoints
        self.sync_apple_health()
        self.sync_scale()

        res = self.fetch_recent_true_coach_workouts()
        if res is not None:
            self.sync_true_coach_workouts(res)

        hevy_default = datetime(2025, 1, 1, tzinfo=UTC)
        previous = checkpoints.read(HEVY_WORKOUT_EVENTS_CHECKPOINT_KEY, hevy_default)
        events = self.sync_hevy_workouts(since=_hevy_events_since(previous, hevy_default))

        self.sync_assessments()
        res = self.fetch_recent_true_coach_workouts()
        if res is not None:
            self.sync_true_coach_workouts(res)

        workouts = self.get_due_workouts(now=ts)
        try:
            routine_batch = self.replace_due_hevy_routines(workouts)
        except (APIError, RuntimeError, SyncApplyError) as exc:
            routine_batch = _failed_routine_replacement_result(exc)

        return events, routine_batch, workouts

    def sync_scale(self) -> None:
        """Import account-owner scale readings before pushing True Coach weights."""
        if self._deps.vesync is not None:
            sync_vesync_weigh_ins(
                self._store, self._deps.vesync, athlete_mode=self._deps.vesync_athlete_mode
            )

    def run(self, *, now: datetime | None = None) -> SyncRunResult:
        """Execute the full sync pipeline with internal checkpoint lifecycle.

        Runs Apple Health import, Hevy incremental sync with checkpoints, assessments, routine
        cleanup, conditional True Coach import, and Hevy routine creation for due workouts.

        Args:
            now (datetime | None, optional): Wall clock override for tests.
                Defaults to ``datetime.now(tz=UTC)``.

        Returns:
            SyncRunResult: Counts, timing, and outcome summary.
        """
        ts = now if now is not None else datetime.now(tz=UTC)
        started = time.perf_counter()

        with WideEvent(operation="sync_run") as evt:
            concept2_fields = self.sync_concept2()
            events, routine_batch, workouts = self._execute_full_sync(ts)
            routine_fields = _routine_replacement_result_fields(
                routine_batch,
                due_workout_count=len(workouts),
            )
            outcome = _sync_outcome(routine_batch)
            if concept2_fields["concept2_status"] == "failed":
                outcome = "failed"
            evt.set(
                hevy_event_count=len(events),
                outcome=outcome,
                **routine_fields,
                **concept2_fields,
            )

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        return SyncRunResult(
            hevy_event_count=len(events),
            **routine_fields,
            **concept2_fields,
            duration_ms=duration_ms,
            outcome=outcome,
        )

    def sync_concept2(self) -> Concept2RunFields:
        """Import optional Concept2 evidence without blocking independent platform work.

        Returns:
            Concept2RunFields: Import counts and safe failure classification.
        """
        fields = Concept2RunFields(
            concept2_status="skipped",
            concept2_imported=0,
            concept2_updated=0,
            concept2_unchanged=0,
            concept2_error=None,
        )
        if self._deps.concept2 is None:
            return fields
        try:
            report = Concept2SyncService(self._store, self._deps.concept2).sync()
        except (APIError, ValueError, RuntimeError, SQLAlchemyError) as error:
            fields.update(
                concept2_status="failed",
                concept2_error=f"Concept2 import failed ({type(error).__name__}); batch rolled back.",
            )
        else:
            fields.update(
                concept2_status="success",
                concept2_imported=report.imported,
                concept2_updated=report.updated,
                concept2_unchanged=report.unchanged,
            )
        return fields

    def sync_apple_health(self) -> None:
        """Import Apple Health metrics and workouts from Dropbox."""
        self._ah_to_tracker.sync_metrics()
        self._ah_to_tracker.sync_workouts()

    def sync_hevy_workouts(self, since: datetime) -> list[UpdatedWorkout | DeletedWorkout]:
        """Fetch Hevy events, update tracker, and cascade to True Coach.

        Args:
            since (datetime): Lower bound for the Hevy events query.

        Returns:
            list[UpdatedWorkout | DeletedWorkout]: Events applied (oldest first).

        Raises:
            RuntimeError: If discovery or downstream work remains unfinished.
        """
        workflow = HevyWorkoutSync(self._deps, self._deps.routine_review_output_root)
        outcome = workflow.run()
        if not outcome["ok"]:
            msg = f"Hevy Result sync has pending work: {outcome}"
            raise RuntimeError(msg)
        return workflow.events

    def sync_true_coach_workouts(self, workouts: WorkoutResponse) -> None:
        """Persist True Coach workout snapshots into the tracker.

        Args:
            workouts (WorkoutResponse): API response containing workouts and items.
        """
        self._tc_to_tracker.sync_workouts(workouts)

    def create_hevy_routine(self, workout_id: int) -> ApplyResult:
        """Build a Hevy routine draft from a strict-safe review plan.

        Args:
            workout_id (int): True Coach workout id to convert.

        Returns:
            ApplyResult: Review bundle and request artifacts for the created Routine.
        """
        return self._routine_creation_review.apply(
            workout_id,
            routine_writer=self._hevy_routine_writer(),
        )

    def replace_due_hevy_routines(
        self,
        workouts: list[TrueCoachWorkout],
    ) -> RoutineReplacementBatchResult:
        """Review-gate a batch of due Routine replacements before mutating Hevy.

        Args:
            workouts (list[TrueCoachWorkout]): Due True Coach workouts to create as Hevy Routines.

        Returns:
            RoutineReplacementBatchResult: Batch status, artifacts, and mutation count.
        """
        return self._routine_replacement_batch.sync(
            workouts,
            mutation=RoutineReplacementBatchMutation(
                routine_writer=self._hevy_routine_writer(),
                list_existing_routines=self.list_hevy_routines,
                delete_routine=self.delete_hevy_routine,
            ),
        )

    def _hevy_routine_writer(self) -> HevyRoutineWriterAdapter:
        return HevyRoutineWriterAdapter(self._deps.hevy)

    def sync_assessments(self) -> None:
        """Push tracker metric rows to True Coach assessments."""
        self._tracker_to_tc.sync_assessments()

    def post_hevy_workout(self, workout_id: int) -> None:
        """Post a completed workout to Hevy from tracker state.

        Args:
            workout_id (int): True Coach workout id backing the tracker workout.
        """
        self._tracker_to_hevy.sync_workout(workout_id)

    def clear_hevy_routines(self, page: int = 1, per_page: int = 10) -> int:
        """Delete existing Hevy routine drafts.

        Args:
            page (int): Page of routines to fetch for deletion.
            per_page (int): Number of routines per page.

        Returns:
            int: Number of routines deleted.
        """
        routines = self._deps.hevy.routines.get(page=page, per_page=per_page)
        if routines is None:
            return 0
        for routine in routines.routines:
            self._deps.hevy.routines.delete(routine.id)
        return len(routines.routines)

    def list_hevy_routines(self, per_page: int = 10) -> list[Routine]:
        """Fetch all visible Hevy routine drafts.

        Args:
            per_page (int): Page size.

        Returns:
            list[Routine]: Routines returned by the Hevy API.
        """
        routines: list[Routine] = []
        page = 1
        while True:
            response = self._deps.hevy.routines.get(page=page, per_page=per_page)
            if response is None:
                return routines
            routines.extend(response.routines)
            if page >= response.page_count:
                return routines
            page += 1

    def delete_hevy_routine(self, routine_id: str) -> None:
        """Delete one Hevy routine draft by id.

        Args:
            routine_id (str): Hevy Routine id to delete.
        """
        self._deps.hevy.routines.delete(routine_id)

    def fetch_recent_true_coach_workouts(self) -> WorkoutResponse | None:
        """Fetch recent True Coach workouts for sync.

        Returns:
            WorkoutResponse | None: API response or ``None`` when empty.
        """
        return self._deps.true_coach.workouts.get(
            order="desc",
            page=1,
            per_page=10,
            states=["pending", "completed", "missed"],
        )

    def get_due_workouts(self, *, now: datetime | None = None) -> list[TrueCoachWorkout]:
        """Return True Coach workouts due by the run date.

        Args:
            now (datetime | None): Clock value for determining the due cutoff.
                Defaults to the current UTC time.

        Returns:
            list[TrueCoachWorkout]: Workouts due on or before the run day's midnight UTC.
        """
        reference = now if now is not None else datetime.now(tz=UTC)
        due = reference.astimezone(UTC).replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )
        with self._store.unit_of_work() as uow:
            return (
                uow.session.query(TrueCoachWorkout)
                .filter(TrueCoachWorkout.due.is_not(None), TrueCoachWorkout.due <= due)
                .all()
            )


class _RoutineReplacementResultFields(TypedDict):
    """Fields derived from a Routine replacement batch for run summaries."""

    routine_replacement_status: RoutineReplacementStatus
    routine_replacement_due_workout_count: int
    routine_replacement_safe_plan_count: int
    routine_replacement_review_required_plan_count: int
    routine_replacement_review_artifact_count: int
    routine_replacement_review_artifact_dirs: tuple[str, ...]
    routine_replacement_error: str | None
    hevy_routines_created: int
    hevy_routines_deleted: int
    true_coach_workouts_synced: int


def _failed_routine_replacement_result(exc: Exception) -> RoutineReplacementBatchResult:
    return RoutineReplacementBatchResult(
        status="failed",
        review_bundles=[],
        apply_results=[],
        error_message=str(exc),
    )


def _sync_outcome(result: RoutineReplacementBatchResult) -> str:
    if result.status == "failed":
        return "failed"
    return "success"


def _hevy_events_since(previous: datetime, default: datetime) -> datetime:
    if previous == default:
        return previous
    return previous - timedelta(seconds=DEFAULT_OVERLAP_SECONDS)


def _hevy_event_source_timestamp(event: UpdatedWorkout | DeletedWorkout) -> datetime:
    if isinstance(event, UpdatedWorkout):
        return _parse_hevy_timestamp(event.workout.updated_at)
    return _parse_hevy_timestamp(event.deleted_at)


def _parse_hevy_timestamp(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00") if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _routine_replacement_result_fields(
    result: RoutineReplacementBatchResult,
    *,
    due_workout_count: int,
) -> _RoutineReplacementResultFields:
    review_bundles = result.review_bundles
    review_required_workout_ids = result.review_required_workout_ids or []
    created_routine_ids = result.created_routine_ids
    review_required_plan_count = len(review_required_workout_ids)
    review_artifact_dirs = tuple(str(bundle.directory) for bundle in review_bundles)
    safe_plan_count = max(len(review_bundles) - review_required_plan_count, 0)
    return {
        "routine_replacement_status": result.status,
        "routine_replacement_due_workout_count": due_workout_count,
        "routine_replacement_safe_plan_count": safe_plan_count,
        "routine_replacement_review_required_plan_count": review_required_plan_count,
        "routine_replacement_review_artifact_count": len(review_artifact_dirs),
        "routine_replacement_review_artifact_dirs": review_artifact_dirs,
        "routine_replacement_error": result.error_message,
        "hevy_routines_created": len(created_routine_ids),
        "hevy_routines_deleted": result.deleted_routine_count,
        "true_coach_workouts_synced": 0,
    }
