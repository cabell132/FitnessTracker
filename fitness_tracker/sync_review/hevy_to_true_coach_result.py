"""Build read-only Hevy to True Coach result sync review bundles."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast
from sqlalchemy.orm import Session

from fitness_tracker.apis.true_coach.exceptions import TrueCoachAPIError
from fitness_tracker.apis.true_coach.types import PutWorkoutItemRequest
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.sync.concept2_tracker.review import apply_concept2_measurements
from fitness_tracker.sync_review.cardio_graphs._sources import reviewed_recordings
from fitness_tracker.database import Store
from fitness_tracker.database.models.hevy_app import HevyAppWorkout
from fitness_tracker.database.models.tracker import Workout as TrackerWorkout
from fitness_tracker.database.models.true_coach import TrueCoachWorkoutItem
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
    review_bundle_dir,
    write_json_artifact,
)

_DECISION_BUILDER = HevyToTrueCoachResultDecisionBuilder()
HevyToTrueCoachResultApplyError = _DecisionApplyError


class HevyToTrueCoachResultReviewError(Exception):
    """Raised when a Hevy to True Coach result review cannot be produced."""


@dataclass(frozen=True)
class HevyToTrueCoachResultReviewBundle:
    """Paths written for one Hevy to True Coach result sync review."""

    directory: Path
    report_path: Path
    plan_path: Path
    decisions_path: Path
    decision_validation_path: Path


@dataclass(frozen=True)
class HevyToTrueCoachResultApplyResult:
    """Paths, request body, and report data for a True Coach result apply."""

    review_bundle: HevyToTrueCoachResultReviewBundle
    request_path: Path
    request: dict[str, Any]
    action: str
    updated_true_coach_workout_item_ids: list[int] = field(default_factory=list)
    omitted_hevy_workout_item_ids: list[int] = field(default_factory=list)
    unresolved_hevy_workout_item_ids: list[int] = field(default_factory=list)
    completion_status: str = "skipped"


@dataclass(frozen=True)
class ResultReviewArtifacts:
    """Rendered artifacts for one Hevy to True Coach result sync review."""

    plan: dict[str, Any]
    decisions: dict[str, Any]
    validation: dict[str, Any]
    report: str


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
            self._add_graphs(uow.orm, plan)
            decisions = (
                load_decisions_file(
                    decisions_path,
                    error_cls=HevyToTrueCoachResultReviewError,
                )
                if decisions_path is not None
                else self._decision_builder.decisions_template(workout.id, plan["items"])
            )
            validation = self._decision_builder.decision_validation(plan, decisions)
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

    def _add_graphs(self, session: Session, plan: dict[str, Any]) -> None:
        if self._cardio_graphs is None:
            return
        directory = review_bundle_dir(
            self._output_root, "hevy-to-truecoach-results", plan["workout"]["hevy_workout_id"]
        )
        recordings = reviewed_recordings(session, plan)
        plan["cardio_graphs"] = self._cardio_graphs.build_recordings(recordings, directory)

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
            request["graph_replacements"] = _graph_replacements(plan, request["cardio_graphs"])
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


def _write_bundle(
    output_root: Path,
    hevy_workout_id: str,
    artifacts: ResultReviewArtifacts,
) -> HevyToTrueCoachResultReviewBundle:
    """Write all result sync review files and return their paths.

    Args:
        output_root (Path): Root directory for report artifacts.
        hevy_workout_id (str): Hevy Workout primary key used in the bundle path.
        artifacts (ResultReviewArtifacts): Rendered artifact payloads to persist.

    Returns:
        HevyToTrueCoachResultReviewBundle: Paths written for the review.
    """
    bundle_dir = review_bundle_dir(output_root, "hevy-to-truecoach-results", hevy_workout_id)
    plan_path = bundle_dir / "plan.json"
    decisions_path = bundle_dir / "result-decisions.json"
    validation_path = bundle_dir / "decision-validation.json"
    report_path = bundle_dir / "report.md"
    write_json_artifact(plan_path, artifacts.plan)
    write_json_artifact(decisions_path, artifacts.decisions)
    write_json_artifact(validation_path, artifacts.validation)
    report_path.write_text(artifacts.report, encoding="utf-8")
    return HevyToTrueCoachResultReviewBundle(
        directory=bundle_dir,
        report_path=report_path,
        plan_path=plan_path,
        decisions_path=decisions_path,
        decision_validation_path=validation_path,
    )


def _apply_update_operations(
    store: Store,
    workout_item_writer: TrueCoachWorkoutItemWriter,
    result: HevyToTrueCoachResultApplyResult,
) -> tuple[list[int], list[int]]:
    hevy_item_ids_by_target_id = _DECISION_BUILDER.hevy_item_ids_by_target_id(
        read_json_object(result.review_bundle.plan_path),
        read_json_object(result.review_bundle.decisions_path),
    )
    updated_item_ids: list[int] = []
    unresolved_hevy_item_ids = list(result.unresolved_hevy_workout_item_ids)
    for update in result.request["update_workout_items"]:
        item_id = _apply_update_operation(
            store,
            workout_item_writer,
            update,
        )
        if item_id is not None:
            for graph in result.request.get("cardio_graphs", []):
                if graph["true_coach_workout_item_id"] == int(update["body"]["workout_item"]["id"]):
                    graph["attachment"] = workout_item_writer.attach_graph(
                        item_id,
                        result.review_bundle.directory / graph["file"],
                    )
                    graph["applied_true_coach_workout_item_id"] = item_id
                    write_json_artifact(result.request_path, result.request)
            updated_item_ids.append(item_id)
            continue
        hevy_item_ids = hevy_item_ids_by_target_id.get(
            int(update["body"]["workout_item"]["id"]), []
        )
        for hevy_item_id in hevy_item_ids:
            if hevy_item_id not in unresolved_hevy_item_ids:
                unresolved_hevy_item_ids.append(hevy_item_id)
    _retire_obsolete_graphs(workout_item_writer, result)
    return updated_item_ids, unresolved_hevy_item_ids


def _retire_obsolete_graphs(
    writer: TrueCoachWorkoutItemWriter, result: HevyToTrueCoachResultApplyResult
) -> None:
    graphs = result.request.get("cardio_graphs", [])
    for replacement in result.request.get("graph_replacements", []):
        target = replacement["true_coach_workout_item_id"]
        applied = [g for g in graphs if g["true_coach_workout_item_id"] == target]
        ids = {g.get("applied_true_coach_workout_item_id") for g in applied}
        if len(ids) == 1 and None not in ids:
            writer.retain_graphs(
                applied[0]["applied_true_coach_workout_item_id"], replacement["files"]
            )
            replacement["applied"] = True
            write_json_artifact(result.request_path, result.request)


def _graph_replacements(plan: dict[str, Any], graphs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    skipped = {
        source
        for item in plan["cardio_graphs"]["skipped"]
        for source in item.get("source_hevy_workout_item_ids", [item["hevy_workout_item_id"]])
    }
    targets = {
        g["true_coach_workout_item_id"] for g in graphs if g.get("kind") == "concept2_comparison"
    }
    replacements = []
    for target in sorted(targets):
        selected = [g for g in graphs if g["true_coach_workout_item_id"] == target]
        sources = {
            source
            for g in selected
            for source in g.get("source_hevy_workout_item_ids", [g["hevy_workout_item_id"]])
        }
        if not sources & skipped:
            replacements.append(
                {"true_coach_workout_item_id": target, "files": [g["file"] for g in selected]}
            )
    return replacements


def _graph_operations(
    plan: dict[str, Any],
    decisions: dict[str, Any],
    request: dict[str, Any],
) -> list[dict[str, Any]]:
    mappings = _DECISION_BUILDER.hevy_item_ids_by_target_id(plan, decisions)
    applied_targets = {u["body"]["workout_item"]["id"] for u in request["update_workout_items"]}
    omitted = {i["hevy_workout_item_id"] for i in decisions["items"] if i.get("action") == "omit"}
    included = {
        source
        for target, sources in mappings.items()
        if target in applied_targets
        for source in sources
    } - omitted
    return [
        {**graph, "true_coach_workout_item_id": target}
        for graph in plan["cardio_graphs"]["graphs"]
        for target, sources in mappings.items()
        if target in applied_targets
        and graph["hevy_workout_item_id"] in sources
        and graph["hevy_workout_item_id"] not in omitted
        and set(graph.get("source_hevy_workout_item_ids", [])).issubset(included)
    ]


def _apply_update_operation(
    store: Store,
    workout_item_writer: TrueCoachWorkoutItemWriter,
    update: dict[str, Any],
) -> int | None:
    body = update["body"]["workout_item"]
    request_body = PutWorkoutItemRequest.model_validate(body)
    if _local_true_coach_item_already_matches(store, request_body):
        return int(body["id"])
    try:
        workout_item_writer.update_workout_item(int(body["id"]), request_body)
        _persist_true_coach_workout_item_update(store, request_body)
        return int(body["id"])
    except TrueCoachAPIError as exc:
        if exc.status_code != 404:
            raise
        repaired_request = _repair_stale_workout_item_request(
            store,
            workout_item_writer,
            request_body,
        )
        if repaired_request is None:
            return None
        workout_item_writer.update_workout_item(repaired_request.id, repaired_request)
        _persist_true_coach_workout_item_update(store, repaired_request)
        return repaired_request.id


def _local_true_coach_item_already_matches(
    store: Store,
    request: PutWorkoutItemRequest,
) -> bool:
    with store.unit_of_work() as uow:
        item = uow.true_coach.get_workout_item(id=request.id)
        if item is None:
            return False
        return (
            item.comment == request.result
            and item.state == request.state
            and item.workout_id == request.workout_id
        )


def _repair_stale_workout_item_request(
    store: Store,
    workout_item_writer: TrueCoachWorkoutItemWriter,
    stale_request: PutWorkoutItemRequest,
) -> PutWorkoutItemRequest | None:
    latest = workout_item_writer.get_recent_workout(stale_request.workout_id)
    if latest is None:
        return None
    workout, workout_items = latest
    with store.unit_of_work() as uow:
        uow.true_coach.add_workout(workout)
        for workout_item in workout_items:
            uow.true_coach.add_workout_item(workout_item)
        uow.cross_domain.insert_tc_tracker_workout_items()
        uow.session.flush()
        refreshed_items = uow.true_coach.get_workout_items(workout_id=stale_request.workout_id)
        target = _matching_refreshed_workout_item(stale_request, refreshed_items)
        if target is None:
            return None
        return _repaired_workout_item_request(stale_request, target)


def _matching_refreshed_workout_item(
    stale_request: PutWorkoutItemRequest,
    refreshed_items: list[TrueCoachWorkoutItem],
) -> TrueCoachWorkoutItem | None:
    candidates = [
        item
        for item in refreshed_items
        if item.id != stale_request.id
        and item.name == stale_request.name
        and item.position == stale_request.position
        and item.exercise_id == stale_request.exercise_id
        and item.assessment_id == stale_request.assessment_id
        and item.is_circuit == stale_request.is_circuit
    ]
    if len(candidates) != 1:
        return None
    return candidates[0]


def _repaired_workout_item_request(
    stale_request: PutWorkoutItemRequest,
    target: TrueCoachWorkoutItem,
) -> PutWorkoutItemRequest:
    return PutWorkoutItemRequest(
        id=cast(int, target.id),
        workout_id=cast(int, target.workout_id),
        name=cast(str, target.name),
        info=str(target.info or ""),
        result=stale_request.result,
        is_circuit=cast(bool, target.is_circuit),
        state="completed",
        state_event="mark_as_completed",
        position=int(target.position or 0),
        assessment_id=cast(int | None, target.assessment_id),
        exercise_id=cast(int | None, target.exercise_id),
    )


def _persist_true_coach_workout_item_update(
    store: Store,
    workout_item: PutWorkoutItemRequest,
) -> None:
    with store.unit_of_work() as uow:
        uow.true_coach.update_workout_item(workout_item)


def _report(plan: dict[str, Any]) -> str:
    workout = plan["workout"]
    lines = [
        f"# Hevy to True Coach Result Sync Review: {workout['hevy_workout_id']}",
        "",
        f"Hevy Workout: {workout['title']}",
        f"True Coach Workout: {workout['true_coach_workout_id'] or 'missing'}",
        "",
        "Artifacts: plan.json, result-decisions.json, decision-validation.json",
        "",
    ]
    for index, item in enumerate(plan["items"], start=1):
        lines.extend(_report_item(index, item))
    return "\n".join(lines).rstrip() + "\n"


def _report_item(index: int, item: dict[str, Any]) -> list[str]:
    target = item["target"]
    lines = [
        f"## {index}. {item['name']}",
        "",
        f"Hevy Workout Item ID: {item['hevy_workout_item_id']}",
        f"Target: {_format_target(target)}",
        f"Formatter: {item['formatter'] or 'unsupported'}",
        "Sets:",
    ]
    lines.extend(f"- {_format_set(set_)}" for set_ in item["sets"])
    lines.append("Proposed result:")
    lines.append("```")
    lines.append(item["proposed_result_text"] or "")
    lines.append("```")
    if item["candidates"]:
        lines.append("Candidate True Coach targets:")
        lines.extend(f"- {_format_target(candidate)}" for candidate in item["candidates"])
    if item["warnings"]:
        lines.extend(f"WARNING: {warning}" for warning in item["warnings"])
    if item["blockers"]:
        lines.extend(f"BLOCKER: {blocker}" for blocker in item["blockers"])
    else:
        lines.append("Blockers: none")
    lines.append("")
    return lines


def _format_target(target: dict[str, Any] | None) -> str:
    if target is None:
        return "missing"
    return (
        f"{target['name']} ({target['true_coach_workout_item_id']}) position={target['position']}"
    )


def _format_set(set_: dict[str, Any]) -> str:
    fields = [
        f"{key}: {set_[key]}"
        for key in ("type", "weight_kg", "reps", "distance_meters", "duration_seconds", "rpe")
        if set_[key] is not None
    ]
    return "; ".join(fields)
