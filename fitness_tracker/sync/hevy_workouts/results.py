"""Review, apply and verify performed results against the True Coach prescription."""

from collections.abc import Callable
from hashlib import sha256
from typing import Any
import json

from fitness_tracker.apis.hevy_app.types import Workout as HevyWorkout
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.database.models.tracker import Workout
from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync.adapters.true_coach_workout_item_writer import (
    TrueCoachWorkoutItemWriterAdapter,
)
from fitness_tracker.sync.hevy_tracker.sync import _true_coach_workout_id
from fitness_tracker.sync.true_coach_tracker.sync import TrueCoachToFitnessTrackerSyncronizer
from fitness_tracker.sync_review.hevy_to_true_coach_result import (
    HevyToTrueCoachResultReviewBundle,
    HevyToTrueCoachResultReviewService,
)
from fitness_tracker.sync.hevy_workouts.evidence import (
    ReviewNeededError,
    _WorkoutRun,
    fingerprint,
    write,
    summary,
)
from fitness_tracker.sync.hevy_workouts.progress import SyncProgress


class ResultSync:
    """Own prescription refresh, result decisions and verified remote application."""

    def __init__(
        self,
        deps: SyncDeps,
        review: HevyToTrueCoachResultReviewService,
        fetch: Callable[[str], tuple[HevyWorkout, WebWorkout]],
    ) -> None:
        """Use the current source reader so apply always checks fresh evidence.

        Args:
            deps (SyncDeps): Platform clients and database.
            review (HevyToTrueCoachResultReviewService): Artifact-backed result review.
            fetch (Callable[[str], tuple[HevyWorkout, WebWorkout]]): Current source reader.
        """
        self.deps, self.store = deps, deps.store
        self.progress, self.review, self.fetch = SyncProgress(deps.store), review, fetch

    def prepare(self, run: _WorkoutRun) -> tuple[HevyToTrueCoachResultReviewBundle, dict[str, Any]]:
        """Refresh prescription evidence and validate source-bound result decisions.

        Args:
            run (_WorkoutRun): Imported source, decisions and mutable evidence.

        Returns:
            tuple[HevyToTrueCoachResultReviewBundle, dict[str, Any]]: Validated review and plan.

        Raises:
            ReviewNeededError: If result decisions still require review.
        """
        workout_id = run.workout_id
        self.progress.save(workout_id, stage="review")
        self.refresh_truecoach(run.source)
        bundle = self.review.write_review(workout_id)
        plan = json.loads(bundle.plan_path.read_text())
        self._bind_prescription(run, plan)
        self._save_result_decisions(run, bundle, plan)
        bundle = self.review.write_review(workout_id, decisions_path=bundle.decisions_path)
        plan, validation = (
            json.loads(bundle.plan_path.read_text()),
            json.loads(bundle.decision_validation_path.read_text()),
        )
        summary(run, plan, validation)
        actionable_warnings = [
            w
            for w in validation["warnings"]
            if w != "Candidate True Coach target found, but the performed Hevy item is not linked"
        ]
        if validation["blockers"] or actionable_warnings:
            msg = "Result review needs decisions; see report.md and sync-decisions.json"
            raise ReviewNeededError(msg)
        self.review.write_apply_request(workout_id, decisions_path=bundle.decisions_path)
        return bundle, plan

    @staticmethod
    def _bind_prescription(run: _WorkoutRun, plan: dict[str, Any]) -> None:
        # Completion changes during apply do not invalidate reviewed prescription content.
        decisions = run.decisions
        prescription = [
            {k: v for k, v in item.items() if k != "state"} for item in plan["target_items"]
        ]
        target_version = sha256(json.dumps(prescription, sort_keys=True).encode()).hexdigest()
        if decisions.results is not None and decisions.prescription_fingerprint != target_version:
            msg = "True Coach prescription changed since review; regenerate decisions"
            raise ReviewNeededError(msg)
        decisions.prescription_fingerprint = target_version

    def _save_result_decisions(
        self, run: _WorkoutRun, bundle: HevyToTrueCoachResultReviewBundle, plan: dict[str, Any]
    ) -> None:
        workout_id, directory, decisions = run.workout_id, run.directory, run.decisions
        result_decisions = decisions.results or json.loads(bundle.decisions_path.read_text())
        if decisions.results is None:
            for item, decision in zip(plan["items"], result_decisions["items"], strict=True):
                if item["target"] is None and len(item["candidates"]) == 1:
                    decision["override_true_coach_workout_item_id"] = item["candidates"][0][
                        "true_coach_workout_item_id"
                    ]
        for decision in result_decisions["items"]:
            decision.setdefault("athlete_notes", None)
        result_decisions["approve_completion"] = True
        result_decisions["allow_partial_apply"] = False
        decisions.results = result_decisions
        write(directory / "sync-decisions.json", decisions.model_dump(mode="json"))
        write(bundle.decisions_path, result_decisions)
        self.progress.save(
            workout_id, decisions=decisions.model_dump(exclude={"source_fingerprint"})
        )

    def apply(
        self, run: _WorkoutRun, bundle: HevyToTrueCoachResultReviewBundle, plan: dict[str, Any]
    ) -> dict[str, Any]:
        """Apply a reviewed plan and verify results and untouched target states.

        Args:
            run (_WorkoutRun): Imported source, decisions and mutable evidence.
            bundle (HevyToTrueCoachResultReviewBundle): Validated review artifacts.
            plan (dict[str, Any]): Exact reviewed target plan.

        Returns:
            dict[str, Any]: Verified outcome and artifact references.

        Raises:
            ReviewNeededError: If Hevy changed before apply.
            ValueError: If an untouched target changed completion state.
        """
        workout_id, directory = run.workout_id, run.directory
        evidence = run.evidence
        if fingerprint(self.fetch(workout_id)[1]) != run.decisions.source_fingerprint:
            msg = "Hevy changed before apply; regenerate review"
            raise ReviewNeededError(msg)
        self.progress.save(workout_id, stage="apply")
        result = self.review.apply(
            workout_id,
            decisions_path=bundle.decisions_path,
            workout_item_writer=TrueCoachWorkoutItemWriterAdapter(self.deps.true_coach),
        )
        self.progress.save(workout_id, stage="verify")
        self.verify_truecoach(result.request)
        updated = set(result.updated_true_coach_workout_item_ids)
        for target in plan["target_items"]:
            if target["true_coach_workout_item_id"] not in updated:
                actual = self.deps.true_coach.workouts.inspect_workout_item(
                    target["true_coach_workout_item_id"]
                )
                if actual is None or actual.state != target["state"]:
                    msg = "Unperformed True Coach item completion changed unexpectedly"
                    raise ValueError(msg)
        evidence["result"] = result.request
        self.progress.save(
            workout_id, status="complete", stage="complete", evidence=evidence, error=None
        )
        return {
            "workout_id": workout_id,
            "status": "complete",
            "title": run.source.title,
            "concept2": evidence.get("concept2", []),
            "directory": str(directory),
            "database": evidence["database"],
            "truecoach_workout_id": result.request["workout_id"],
            "updated_items": result.updated_true_coach_workout_item_ids,
            "omitted_items": result.omitted_hevy_workout_item_ids,
            "graphs": plan.get("cardio_graphs", {}),
        }

    def refresh_truecoach(self, source: HevyWorkout) -> None:
        """Refresh exactly the identified prescription and attach its canonical Workout.

        Args:
            source (HevyWorkout): Fresh public Hevy Workout.

        Raises:
            ReviewNeededError: If evidence is missing, inconsistent, or requires review.
            ValueError: If evidence is missing, inconsistent, or requires review.
        """
        target_id = _true_coach_workout_id(source)
        if target_id is None:
            msg = "No True Coach Workout ID; resolve Workout correspondence"
            raise ReviewNeededError(msg)
        response = self.deps.true_coach.workouts.inspect(target_id)
        if response is None or not any(w.id == target_id for w in response.workouts):
            msg = "True Coach target was not returned"
            raise ValueError(msg)
        TrueCoachToFitnessTrackerSyncronizer(self.store, self.deps.true_coach).sync_workouts(
            response
        )
        with self.store.unit_of_work() as tx:
            performed = tx.orm.query(Workout).filter_by(hevy_app_id=source.id).one()
            prescribed = tx.orm.query(Workout).filter_by(true_coach_id=target_id).one()
            if prescribed.id != performed.id:
                for item in list(prescribed.workout_items):
                    item.workout = performed
                tx.orm.flush()
                tx.orm.delete(prescribed)
                tx.orm.flush()
                performed.true_coach_id = target_id

    def verify_truecoach(self, request: dict[str, Any]) -> None:
        """Fetch every affected result and the Workout completion state after applying.

        Args:
            request (dict[str, Any]): Exact applied True Coach request.

        Raises:
            ValueError: If evidence is missing, inconsistent, or requires review.
        """
        for update in request["update_workout_items"]:
            expected = update["body"]["workout_item"]
            actual = self.deps.true_coach.workouts.inspect_workout_item(expected["id"])
            if actual is None or actual.result != expected["result"] or actual.state != "completed":
                msg = f"True Coach result verification failed for {expected['id']}"
                raise ValueError(msg)
        response = self.deps.true_coach.workouts.inspect(request["workout_id"])
        if response is None or not any(
            w.id == request["workout_id"] and w.state == "completed" for w in response.workouts
        ):
            msg = "True Coach Workout completion verification failed"
            raise ValueError(msg)
