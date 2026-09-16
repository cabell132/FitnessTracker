"""Own the full agent sync sequence and retain retries after import checkpoints advance."""

from datetime import UTC, datetime, timedelta
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any
import json

from pydantic import BaseModel, ConfigDict, Field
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
from fitness_tracker.database.models.tracker import Workout
from fitness_tracker.database.models.hevy_app import HevyAppExercise
from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync.adapters.database_checkpoint_store import advance_checkpoint
from fitness_tracker.sync.adapters.true_coach_workout_item_writer import (
    TrueCoachWorkoutItemWriterAdapter,
)
from fitness_tracker.sync.concept2_tracker import Concept2SyncService
from fitness_tracker.sync.concept2_tracker.matching import match_recordings, machine_type, SetMatch
from fitness_tracker.sync.hevy_tracker.sync import _true_coach_workout_id
from fitness_tracker.sync.true_coach_tracker.sync import TrueCoachToFitnessTrackerSyncronizer
from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder, DropboxHealthExports
from fitness_tracker.sync_review.hevy_to_true_coach_result import (
    HevyToTrueCoachResultReviewService,
    HevyToTrueCoachResultReviewBundle,
    HevyToTrueCoachResultReviewError,
    HevyToTrueCoachResultApplyError,
)
from fitness_tracker.sync.hevy_workouts.importing import (
    persist_workout,
    verify_workout,
    verify_snapshot,
    delete_source_workout,
)
from fitness_tracker.sync.hevy_workouts.progress import SyncProgress, SyncStatus
from fitness_tracker.sync.hevy_workouts.reconciliation import reconcile


class SyncDecisions(BaseModel):
    """Agent decisions bound to the exact source evidence shown in the review."""

    model_config = ConfigDict(extra="forbid")
    source_fingerprint: str
    prescription_fingerprint: str | None = None
    concept2: dict[str, str] = Field(default_factory=dict)
    results: dict[str, Any] | None = None


class ReviewNeededError(ValueError):
    """A reviewed correspondence is required before further remote changes."""


def fingerprint(workout: WebWorkout) -> str:
    """Hash performed content, ignoring source timestamps that change on unrelated saves.

    Args:
        workout (WebWorkout): Rich performed Workout.

    Returns:
        str: Result of the operation.
    """
    data = workout.model_dump(mode="json", exclude={"updated_at", "created_at"})
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


@dataclass
class _WorkoutRun:
    workout_id: str
    directory: Path
    source: HevyWorkout
    rich: WebWorkout
    decisions: SyncDecisions
    evidence: dict[str, Any]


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
        self.events = sorted(self._fetch_events(since), key=_event_timestamp)
        selected = []
        for event in self.events:
            if isinstance(event, UpdatedWorkout):
                self._import_event(event, overlap)
                if self.progress.get(event.workout.id)["status"] != "complete":
                    selected.append(event.workout.id)
            else:
                self._delete_event(event, overlap)
        return selected

    def _fetch_events(self, since: datetime) -> list[UpdatedWorkout | DeletedWorkout]:
        first = self.deps.hevy.workouts.get_workout_events(since=since)
        if first is None:
            msg = "Hevy events response missing"
            raise RuntimeError(msg)
        events = list(first.events)
        for page in range(2, first.page_count + 1):
            response = self.deps.hevy.workouts.get_workout_events(since=since, page=page)
            if response is None:
                msg = "Hevy events page missing"
                raise RuntimeError(msg)
            events.extend(response.events)
        return events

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
        self._concept2(run, review_only=review_only)
        bundle, plan = self._prepare_results(run)
        if review_only:
            self.progress.save(workout_id, status="review_ready")
            return {
                "workout_id": workout_id,
                "status": "review_ready",
                "directory": str(run.directory),
            }
        return self._apply_results(run, bundle, plan)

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

    def _concept2(self, run: _WorkoutRun, *, review_only: bool) -> None:
        workout_id, directory = run.workout_id, run.directory
        rich = run.rich
        decisions, evidence = run.decisions, run.evidence
        if any(machine_type(e.title, e.exercise_template_id) for e in rich.exercises):
            matches = self._matches(rich)
            evidence["concept2"] = [m.model_dump(mode="json") for m in matches]
            self.write(directory / "sync-decisions.json", decisions.model_dump(mode="json"))
            self.write(directory / "concept2-matches.json", evidence["concept2"])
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
        corrections = reconcile(self.store, rich, (matches, decisions.concept2))
        if corrections:
            self.progress.save(workout_id, stage="hevy_corrections")
            self.write(
                directory / "hevy-corrections.json",
                [c.model_dump(mode="json") for c in corrections],
            )
            rich = self.deps.hevy.workouts.correct_sets(workout_id, rich, corrections)
            source, rich = self.fetch(workout_id)
            with self.store.unit_of_work() as tx:
                persist_workout(tx, source, rich)
                verify_snapshot(tx, source, rich)
            evidence["database"] = verify_workout(self.store, source, rich)
            self.write(directory / "hevy-after.json", rich.model_dump(mode="json"))
            version = fingerprint(rich)
            decisions.source_fingerprint = version
            self.progress.save(workout_id, source_version=version, evidence=evidence)
            self.write(directory / "sync-decisions.json", decisions.model_dump(mode="json"))
        run.source, run.rich = source, rich

    def _prepare_results(
        self, run: _WorkoutRun
    ) -> tuple[HevyToTrueCoachResultReviewBundle, dict[str, Any]]:
        workout_id, decisions = run.workout_id, run.decisions
        self.progress.save(workout_id, stage="review")
        self.refresh_truecoach(run.source)
        bundle = self.review.write_review(workout_id)
        plan = json.loads(bundle.plan_path.read_text())
        prescription = [
            {k: v for k, v in item.items() if k != "state"} for item in plan["target_items"]
        ]
        target_version = sha256(json.dumps(prescription, sort_keys=True).encode()).hexdigest()
        if decisions.results is not None and decisions.prescription_fingerprint != target_version:
            msg = "True Coach prescription changed since review; regenerate decisions"
            raise ReviewNeededError(msg)
        decisions.prescription_fingerprint = target_version
        self._save_result_decisions(run, bundle, plan)
        bundle = self.review.write_review(workout_id, decisions_path=bundle.decisions_path)
        validation = json.loads(bundle.decision_validation_path.read_text())
        self.summary(run, plan, validation)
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
        self.write(directory / "sync-decisions.json", decisions.model_dump(mode="json"))
        self.write(bundle.decisions_path, result_decisions)
        self.progress.save(
            workout_id, decisions=decisions.model_dump(exclude={"source_fingerprint"})
        )

    def _apply_results(
        self, run: _WorkoutRun, bundle: HevyToTrueCoachResultReviewBundle, plan: dict[str, Any]
    ) -> dict[str, Any]:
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

    @staticmethod
    def write(path: Path, value: Any) -> None:
        """Atomically write evidence, preserving previous content by digest on change.

        Args:
            path (Path): Artifact destination.
            value (Any): Serializable evidence to preserve.
        """
        content = json.dumps(value, indent=2, sort_keys=True) + "\n"
        if path.exists() and path.read_text() != content:
            old = path.read_bytes()
            (path.parent / f"{path.stem}.{sha256(old).hexdigest()[:12]}{path.suffix}").write_bytes(
                old
            )
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(content)
        temporary.replace(path)

    @staticmethod
    def summary(run: _WorkoutRun, plan: dict, validation: dict) -> None:
        """Gather the agent's next decisions in one compact review artifact.

        Args:
            run (_WorkoutRun): Evidence and decisions for this Workout attempt.
            plan (dict): Performed-item and target review plan.
            validation (dict): Validated decision blockers and warnings.
        """
        directory, evidence = run.directory, run.evidence
        lines = [
            "# Hevy Workout sync review",
            "",
            f"Database: {evidence.get('database')}",
            f"Blockers: {validation['blockers']}",
            f"Warnings: {validation['warnings']}",
            "",
            "Concept2 matches: concept2-matches.json",
            "Exercise mappings, result text and graphs: report.md",
            "Edit sync-decisions.json; rerun sync-hevy with --decisions.",
            "",
        ]
        lines.extend(
            f"- {item['name']}: {item.get('proposed_result_text')}" for item in plan["items"]
        )
        (directory / "sync-report.md").write_text("\n".join(lines))


def _event_timestamp(event: UpdatedWorkout | DeletedWorkout) -> datetime:
    value = event.workout.updated_at if isinstance(event, UpdatedWorkout) else event.deleted_at
    timestamp = datetime.fromisoformat(value)
    return timestamp.replace(tzinfo=UTC) if timestamp.tzinfo is None else timestamp.astimezone(UTC)
