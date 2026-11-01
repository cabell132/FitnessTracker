"""Reconcile Concept2 recordings with imported Hevy evidence before result review."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from fitness_tracker.apis.hevy_app.types import Workout as HevyWorkout
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync.concept2_tracker import Concept2SyncService
from fitness_tracker.sync.concept2_tracker.matching import match_recordings, machine_type, SetMatch
from fitness_tracker.sync.hevy_workouts.evidence import (
    ReviewNeededError,
    _WorkoutRun,
    fingerprint,
    write,
)
from fitness_tracker.sync.hevy_workouts.importing import (
    persist_workout,
    verify_snapshot,
    verify_workout,
)
from fitness_tracker.sync.hevy_workouts.progress import SyncProgress
from fitness_tracker.sync.hevy_workouts.reconciliation import reconcile


class Concept2Reconciliation:
    """Resolve recording choices and verify corrections through a fresh source read."""

    def __init__(
        self, deps: SyncDeps, fetch: Callable[[str], tuple[HevyWorkout, WebWorkout]]
    ) -> None:
        """Use live source evidence to verify every applied correction.

        Args:
            deps (SyncDeps): Platform clients and database.
            fetch (Callable[[str], tuple[HevyWorkout, WebWorkout]]): Fresh source reader.
        """
        self.deps, self.store = deps, deps.store
        self.progress, self.fetch = SyncProgress(deps.store), fetch

    def reconcile(self, run: _WorkoutRun, *, review_only: bool) -> None:
        """Prepare matching evidence and apply approved corrections unless reviewing.

        Args:
            run (_WorkoutRun): Imported source, decisions and mutable evidence.
            review_only (bool): Prepare evidence without remote writes.

        Raises:
            ReviewNeededError: If recording correspondence requires a decision.
        """
        workout_id, directory = run.workout_id, run.directory
        rich = run.rich
        decisions, evidence = run.decisions, run.evidence
        if any(machine_type(e.title, e.exercise_template_id) for e in rich.exercises):
            matches = self._matches(rich)
            evidence["concept2"] = [m.model_dump(mode="json") for m in matches]
            write(directory / "sync-decisions.json", decisions.model_dump(mode="json"))
            write(directory / "concept2-matches.json", evidence["concept2"])
            self.progress.save(workout_id, evidence=evidence)
            unresolved = [
                m
                for m in matches
                if m.candidates
                and m.selected is None
                and f"{m.exercise_index}:{m.set_index}" not in decisions.concept2
            ]
            if unresolved:
                msg = "Concept2 matches need review in concept2-matches.json"
                raise ReviewNeededError(msg)
            if not review_only:
                self._correct_hevy(run, matches)

    def _matches(self, rich: WebWorkout) -> list[SetMatch]:
        start = datetime.fromtimestamp(rich.start_time, UTC).date() - timedelta(days=1)
        end = datetime.fromtimestamp(rich.end_time, UTC).date() + timedelta(days=1)
        if self.deps.concept2 is None:
            msg = "Concept2 authentication is required for this Workout"
            raise ValueError(msg)
        documents = self.deps.concept2.results(from_date=start, to_date=end)
        if len({d.result.user_id for d in documents}) > 1:
            msg = "Concept2 recordings span multiple accounts"
            raise ValueError(msg)
        Concept2SyncService(self.store).import_documents(documents)
        return match_recordings(rich, documents)

    def _correct_hevy(self, run: _WorkoutRun, matches: list[SetMatch]) -> None:
        workout_id, directory = run.workout_id, run.directory
        source, rich = run.source, run.rich
        decisions, evidence = run.decisions, run.evidence
        corrections = reconcile(
            self.store,
            rich,
            (matches, decisions.concept2),
            timing_choices=decisions.concept2_timing,
            early_start_approvals=decisions.concept2_early_start,
        )
        if corrections:
            self.progress.save(workout_id, stage="hevy_corrections")
            write(
                directory / "hevy-corrections.json",
                [c.model_dump(mode="json") for c in corrections],
            )
            rich = self.deps.hevy.workouts.correct_sets(workout_id, rich, corrections)
            source, rich = self.fetch(workout_id)
            with self.store.unit_of_work() as tx:
                persist_workout(tx, source, rich)
                verify_snapshot(tx, source, rich)
            evidence["database"] = verify_workout(self.store, source, rich)
            write(directory / "hevy-after.json", rich.model_dump(mode="json"))
            version = fingerprint(rich)
            decisions.source_fingerprint = version
            self.progress.save(workout_id, source_version=version, evidence=evidence)
            write(directory / "sync-decisions.json", decisions.model_dump(mode="json"))
        run.source, run.rich = source, rich
