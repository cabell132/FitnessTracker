"""Build True Coach Result payloads and item/completion reports."""

from __future__ import annotations
from typing import Any
from fitness_tracker.sync_review.hevy.models import HevyToTrueCoachResultApplyError
from fitness_tracker.sync_review.hevy.mappings import (
    _decision_items_by_hevy_id,
    _effective_target_id,
    _is_target_mapping_blocker,
    _target_items_by_id,
    _item_mappings,
)


def _build_true_coach_update_request(
    plan: dict[str, Any],
    decisions: dict[str, Any],
) -> dict[str, Any]:
    decision_items = _decision_items_by_hevy_id(decisions)
    targets = _target_items_by_id(plan)
    allow_partial = bool(decisions.get("allow_partial_apply"))
    grouped_items: dict[int, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for item in plan["items"]:
        for selected, decision in _item_mappings(
            item, decision_items.get(item["hevy_workout_item_id"], {})
        ):
            if not _is_sync_item_with_result(selected, decision):
                continue
            if allow_partial and not _is_safe_partial_sync_item(selected, decision, targets):
                continue
            target_id = _effective_target_id(selected, decision)
            if target_id is None:
                msg = f"Hevy item {item['hevy_workout_item_id']} has no True Coach target"
                raise HevyToTrueCoachResultApplyError(msg)
            grouped_items.setdefault(target_id, []).append((selected, decision))
    updates = [
        _true_coach_update_operation(target_id, item_decisions, targets)
        for target_id, item_decisions in grouped_items.items()
    ]
    return {
        "workout_id": plan["workout"]["true_coach_workout_id"],
        "hevy_workout_id": plan["workout"]["hevy_workout_id"],
        "mark_workout_completed": bool(decisions.get("approve_completion") and not allow_partial),
        "completion_status": "skipped",
        "update_workout_items": updates,
    }


def _apply_report(
    plan: dict[str, Any],
    decisions: dict[str, Any],
    request: dict[str, Any],
) -> dict[str, Any]:
    unresolved_hevy_workout_item_ids = _unresolved_hevy_item_ids(plan, decisions, request)
    return {
        "updated_true_coach_workout_item_ids": _updated_true_coach_item_ids(request),
        "omitted_hevy_workout_item_ids": _omitted_hevy_item_ids(plan, decisions),
        "unresolved_hevy_workout_item_ids": unresolved_hevy_workout_item_ids,
        "completion_status": _completion_status(
            approve_completion=bool(decisions.get("approve_completion")),
            unresolved_hevy_workout_item_ids=unresolved_hevy_workout_item_ids,
            completion_allowed=bool(request["mark_workout_completed"]),
        ),
    }


def _updated_true_coach_item_ids(request: dict[str, Any]) -> list[int]:
    if "updated_true_coach_workout_item_ids" in request:
        return [int(item_id) for item_id in request["updated_true_coach_workout_item_ids"]]
    return [
        int(update["body"]["workout_item"]["id"])
        for update in request.get("update_workout_items", [])
    ]


def _completion_status(
    *,
    approve_completion: bool,
    unresolved_hevy_workout_item_ids: list[int],
    completion_allowed: bool,
) -> str:
    if not approve_completion:
        return "skipped"
    if unresolved_hevy_workout_item_ids or not completion_allowed:
        return "blocked"
    return "performed"


def _hevy_item_ids_by_target_id(
    plan: dict[str, Any],
    decisions: dict[str, Any],
) -> dict[int, list[int]]:
    decision_items = _decision_items_by_hevy_id(decisions)
    hevy_item_ids_by_target_id: dict[int, list[int]] = {}
    for item in plan["items"]:
        for selected, decision in _item_mappings(
            item, decision_items.get(item["hevy_workout_item_id"], {})
        ):
            if decision.get("action") == "omit":
                continue
            target_id = _effective_target_id(selected, decision)
            if target_id is not None:
                hevy_item_ids_by_target_id.setdefault(target_id, []).append(
                    int(item["hevy_workout_item_id"])
                )
    return hevy_item_ids_by_target_id


def _omitted_hevy_item_ids(plan: dict[str, Any], decisions: dict[str, Any]) -> list[int]:
    decision_items = _decision_items_by_hevy_id(decisions)
    return [
        int(item["hevy_workout_item_id"])
        for item in plan["items"]
        if decision_items.get(item["hevy_workout_item_id"], {}).get("action") == "omit"
    ]


def _unresolved_hevy_item_ids(
    plan: dict[str, Any],
    decisions: dict[str, Any],
    request: dict[str, Any],
) -> list[int]:
    decision_items = _decision_items_by_hevy_id(decisions)
    updated_target_ids = set(_updated_true_coach_item_ids(request))
    targets = _target_items_by_id(plan)
    unresolved_ids = []
    for item in plan["items"]:
        if decision_items.get(item["hevy_workout_item_id"], {}).get("action") == "omit":
            continue
        mappings = _item_mappings(item, decision_items.get(item["hevy_workout_item_id"], {}))
        target_ids = {_effective_target_id(selected, decision) for selected, decision in mappings}
        if not target_ids.issubset(targets) or not target_ids.issubset(updated_target_ids):
            unresolved_ids.append(int(item["hevy_workout_item_id"]))
    return unresolved_ids


def _is_sync_item_with_result(item: dict[str, Any], decision: dict[str, Any]) -> bool:
    return decision.get("action", "sync") == "sync" and item.get("proposed_result_text") is not None


def _is_safe_partial_sync_item(
    item: dict[str, Any],
    decision: dict[str, Any],
    targets: dict[int, dict[str, Any]],
) -> bool:
    target_id = _effective_target_id(item, decision)
    unresolved_item_blockers = [
        blocker for blocker in item["blockers"] if not _is_target_mapping_blocker(blocker)
    ]
    return target_id in targets and not unresolved_item_blockers


def _true_coach_update_operation(
    target_id: int,
    item_decisions: list[tuple[dict[str, Any], dict[str, Any]]],
    targets: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    target = targets[target_id]
    return {
        "method": "PUT",
        "endpoint": f"workout_items/{target_id}",
        "body": {"workout_item": _true_coach_workout_item_payload(target, item_decisions)},
    }


def _true_coach_workout_item_payload(
    target: dict[str, Any],
    item_decisions: list[tuple[dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    return {
        "id": target["true_coach_workout_item_id"],
        "workout_id": target["workout_id"],
        "name": target["name"],
        "info": target["info"],
        "result": _combined_result_text(item_decisions, target),
        "is_circuit": target["is_circuit"],
        "state": "completed",
        "state_event": "mark_as_completed",
        "position": target["position"] or 0,
        "assessment_id": target["assessment_id"],
        "exercise_id": target["exercise_id"],
    }


def _combined_result_text(
    item_decisions: list[tuple[dict[str, Any], dict[str, Any]]], target: dict[str, Any]
) -> str:
    return "\n".join(
        result_text
        for item, decision in item_decisions
        if (result_text := _result_text(item, decision, target))
    ).strip()


def _result_text(item: dict[str, Any], decision: dict[str, Any], target: dict[str, Any]) -> str:
    context_lines = []
    performed_as = str(decision.get("performed_as") or "").strip()
    if performed_as:
        context_lines.append(f"Performed as: {performed_as}")
    order_context = str(decision.get("order_context") or "").strip()
    if order_context:
        context_lines.append(f"Order context: {order_context}")
    context_lines.append(str(item["proposed_result_text"]).strip())
    if decision.get("athlete_notes") is not None:
        if not isinstance(decision["athlete_notes"], str):
            msg = "athlete_notes must be a string or null"
            raise HevyToTrueCoachResultApplyError(msg)
        notes = decision["athlete_notes"].strip()
    else:
        prescription = {line.strip() for line in str(target.get("info") or "").splitlines()}
        prescription.update(item.get("prescription_note_lines", []))
        notes = "\n".join(
            line
            for line in str(item.get("notes") or "").splitlines()
            if line.strip() not in prescription
            and not line.strip().startswith(
                (
                    "TrueCoachWorkoutId:",
                    "RoutineBatch:",
                    "TrueCoachWorkoutItemId:",
                    "Concept2Result:",
                )
            )
        ).strip()
    if notes:
        context_lines.append(notes)
    return "\n".join(context_lines).strip()
