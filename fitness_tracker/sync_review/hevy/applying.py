"""Apply reviewed Result updates, attachments and stale True Coach ID recovery."""

from __future__ import annotations
from typing import Any, cast
from fitness_tracker.apis.true_coach.exceptions import TrueCoachAPIError
from fitness_tracker.apis.true_coach.types import PutWorkoutItemRequest
from fitness_tracker.database import Store
from fitness_tracker.database.models.true_coach import TrueCoachWorkoutItem
from fitness_tracker.sync.ports.true_coach_workout_item_writer import TrueCoachWorkoutItemWriter
from fitness_tracker.sync_review.hevy.models import HevyToTrueCoachResultApplyResult
from fitness_tracker.sync_review.hevy_to_true_coach_result_decisions import (
    HevyToTrueCoachResultDecisionBuilder,
)
from fitness_tracker.sync_review.workflow import read_json_object, write_json_artifact

_DECISION_BUILDER = HevyToTrueCoachResultDecisionBuilder()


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
