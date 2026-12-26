"""Build read-only Hevy to True Coach result sync review bundles."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from sqlalchemy.orm import Session

from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.sync.concept2_tracker.review import apply_concept2_measurements
from fitness_tracker.database import Store
from fitness_tracker.database.models.hevy_app import HevyAppWorkout
from fitness_tracker.database.models.tracker import Workout as TrackerWorkout
from fitness_tracker.sync_review.result_notes import add_prescription_notes
from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder
from fitness_tracker.sync_review.hevy_to_true_coach_result_decisions import (
    HevyToTrueCoachResultApplyError as _DecisionApplyError,
    HevyToTrueCoachResultDecisionBuilder,
)
from fitness_tracker.sync_review.hevy_to_true_coach_result_planner import (
    HevyToTrueCoachResultSyncPlanner,
)
from fitness_tracker.sync.ports.true_coach_workout_item_writer import TrueCoachWorkoutItemWriter
from fitness_tracker.sync_review.workflow import (
    load_decisions_file,
    read_json_object,
    write_json_artifact,
)

from fitness_tracker.sync_review.hevy.models import (
    HevyToTrueCoachResultReviewError,
    HevyToTrueCoachResultReviewBundle,
    HevyToTrueCoachResultApplyResult,
    ResultReviewArtifacts,
)
from fitness_tracker.sync_review.hevy.artifacts import _write_bundle, _report
from fitness_tracker.sync_review.hevy.applying import _apply_update_operations
from fitness_tracker.sync_review.hevy.graphs import (
    ResultGraphReview,
    _graph_operations,
    _graph_replacements,
)

_DECISION_BUILDER = HevyToTrueCoachResultDecisionBuilder()
HevyToTrueCoachResultApplyError = _DecisionApplyError


class HevyToTrueCoachResultReviewService:
    """Create review artifacts for one performed Hevy Workout."""

    def __init__(  # noqa: PLR0913 - independent optional evidence readers
        self,
        store: Store,
        output_root: Path = Path("reports"),
        *,
        workout_reader: Callable[[str], WebWorkout] | None = None,
        cardio_graphs: CardioGraphBuilder | None = None,
    ) -> None:
        """Create the service.

        Args:
            store (Store): Local database snapshot.
            output_root (Path): Root under which result sync review artifacts are written.
            workout_reader (Callable[[str], WebWorkout] | None): Optional rich Hevy snapshot reader.
            cardio_graphs (CardioGraphBuilder | None): Optional Apple Health graph builder.
        """
        self._workout_reader = workout_reader
        self._cardio_graphs = cardio_graphs
        self._store = store
        self._output_root = output_root
        self._planner = HevyToTrueCoachResultSyncPlanner()
        self._decision_builder = _DECISION_BUILDER

    def write_review(
        self,
        hevy_workout_id: str,
        decisions_path: Path | None = None,
    ) -> HevyToTrueCoachResultReviewBundle:
        """Write read-only result sync review artifacts for one Hevy Workout id.

        Args:
            hevy_workout_id (str): Hevy Workout primary key to review.
            decisions_path (Path | None): Optional editable decisions JSON to validate.

        Returns:
            HevyToTrueCoachResultReviewBundle: Paths written by the service.

        Raises:
            HevyToTrueCoachResultReviewError: If the Hevy Workout is missing locally.
        """
        with self._store.unit_of_work() as uow:
            workout = uow.hevy.get_workout(id=hevy_workout_id)
            if not isinstance(workout, HevyAppWorkout):
                msg = f"Hevy Workout {hevy_workout_id} was not found in the local DB"
                raise HevyToTrueCoachResultReviewError(msg)

            tracker_workout = (
                uow.session.query(TrackerWorkout).filter_by(hevy_app_id=workout.id).one_or_none()
            )
            rich_workout = self._workout_reader(hevy_workout_id) if self._workout_reader else None
            plan = self._planner.plan(workout, tracker_workout, rich_workout)
            add_prescription_notes(plan, self._output_root, rich_workout)
            apply_concept2_measurements(uow.concept2.session, plan)
            decisions = (
                load_decisions_file(
                    decisions_path,
                    error_cls=HevyToTrueCoachResultReviewError,
                )
                if decisions_path is not None
                else self._decision_builder.decisions_template(workout.id, plan["items"])
            )
            validation = self._decision_builder.decision_validation(plan, decisions)
            self._add_graphs(uow.orm, plan, decisions)
            report = _report(plan)
            if "cardio_graphs" in plan:
                report += "\n## Cardio graphs\n\n"
                report += "\n".join(
                    f"- [{g['title']}]({g['file']})" for g in plan["cardio_graphs"]["graphs"]
                )
                report += (
                    "\n"
                    + "\n".join(
                        f"- Item {g['hevy_workout_item_id']}, Set {g['set_index'] + 1}: {g['reason']}"
                        for g in plan["cardio_graphs"]["skipped"]
                    )
                    + "\n"
                )

        return _write_bundle(
            self._output_root,
            hevy_workout_id,
            ResultReviewArtifacts(
                plan=plan,
                decisions=decisions,
                validation=validation,
                report=report,
            ),
        )

    def _add_graphs(
        self, session: Session, plan: dict[str, Any], decisions: dict[str, Any]
    ) -> None:
        ResultGraphReview(
            self._cardio_graphs, self._output_root, self._decision_builder
        ).add_graphs(session, plan, decisions)

    def write_apply_request(
        self,
        hevy_workout_id: str,
        decisions_path: Path | None = None,
    ) -> HevyToTrueCoachResultApplyResult:
        """Write the exact True Coach update request for a reviewed dry-run apply.

        Args:
            hevy_workout_id (str): Hevy Workout primary key to apply from review.
            decisions_path (Path | None): Optional editable decisions JSON to apply.

        Returns:
            HevyToTrueCoachResultApplyResult: Dry-run request artifact details.
        """
        bundle = self.write_review(hevy_workout_id, decisions_path=decisions_path)
        plan = read_json_object(bundle.plan_path)
        decisions = read_json_object(bundle.decisions_path)
        validation = read_json_object(bundle.decision_validation_path)
        self._decision_builder.validate_apply_request(validation, decisions)
        request = self._decision_builder.build_true_coach_update_request(plan, decisions)
        if "cardio_graphs" in plan:
            request["cardio_graphs"] = _graph_operations(plan, decisions, request)
            request["graph_replacements"] = _graph_replacements(
                plan, decisions, request["cardio_graphs"]
            )
        report = self._decision_builder.apply_report(plan, decisions, request)
        request.update(report)
        request_path = bundle.directory / "truecoach-update-request.json"
        write_json_artifact(request_path, request)
        return HevyToTrueCoachResultApplyResult(
            review_bundle=bundle,
            request_path=request_path,
            request=request,
            action="dry_run",
            updated_true_coach_workout_item_ids=report["updated_true_coach_workout_item_ids"],
            omitted_hevy_workout_item_ids=report["omitted_hevy_workout_item_ids"],
            unresolved_hevy_workout_item_ids=report["unresolved_hevy_workout_item_ids"],
            completion_status=report["completion_status"],
        )

    def apply(
        self,
        hevy_workout_id: str,
        *,
        workout_item_writer: TrueCoachWorkoutItemWriter,
        decisions_path: Path | None = None,
    ) -> HevyToTrueCoachResultApplyResult:
        """Apply reviewed True Coach Workout Item updates from the dry-run request.

        Args:
            hevy_workout_id (str): Hevy Workout primary key to apply.
            workout_item_writer (TrueCoachWorkoutItemWriter): True Coach mutation port.
            decisions_path (Path | None): Optional editable decisions JSON to apply.

        Returns:
            HevyToTrueCoachResultApplyResult: Apply artifact details and item-level report.
        """
        result = self.write_apply_request(hevy_workout_id, decisions_path=decisions_path)
        updated_item_ids, unresolved_hevy_item_ids = _apply_update_operations(
            self._store,
            workout_item_writer,
            result,
        )

        should_complete = result.request["mark_workout_completed"] and not unresolved_hevy_item_ids
        if should_complete:
            workout_item_writer.mark_workout_completed(int(result.request["workout_id"]))
        completion_requested = result.completion_status != "skipped"
        completion_status = self._decision_builder.completion_status(
            approve_completion=completion_requested,
            unresolved_hevy_workout_item_ids=unresolved_hevy_item_ids,
            completion_allowed=should_complete,
        )
        applied_request = {
            **result.request,
            "mark_workout_completed": should_complete,
            "completion_status": completion_status,
            "updated_true_coach_workout_item_ids": updated_item_ids,
            "unresolved_hevy_workout_item_ids": unresolved_hevy_item_ids,
        }
        write_json_artifact(result.request_path, applied_request)
        return replace(
            result,
            action="applied",
            request=applied_request,
            updated_true_coach_workout_item_ids=updated_item_ids,
            unresolved_hevy_workout_item_ids=unresolved_hevy_item_ids,
            completion_status=completion_status,
        )
