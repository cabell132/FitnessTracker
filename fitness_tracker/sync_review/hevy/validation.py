"""Validate reviewed decisions before any True Coach Result mutation."""

from __future__ import annotations
from dataclasses import dataclass
from typing import Any
from fitness_tracker.sync_review.hevy.models import HevyToTrueCoachResultApplyError
from fitness_tracker.sync_review.hevy.mappings import (
    _decision_items_by_hevy_id,
    _decision_item_rows,
    _effective_target_id,
    _is_target_mapping_blocker,
    _target_items_by_id,
    _item_mappings,
)

PARTIAL_APPLY_BLOCKER_PREFIXES = (
    "Unsupported Hevy exercise type for True Coach result formatting",
    "Missing Hevy exercise template for performed Hevy item",
    "Missing True Coach Workout Item link for performed Hevy item",
    "Ambiguous True Coach target for unlinked performed Hevy item",
    "Completion approval is unsafe while result mapping blockers remain",
)


@dataclass
class DecisionValidationState:
    """Mutable state for one decision validation pass."""

    target_items: dict[int, dict[str, Any]]
    used_hevy_item_ids: dict[int, int]
    used_target_ids: dict[int, list[int]]


def _decisions_template(hevy_workout_id: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "hevy_workout_id": hevy_workout_id,
        "allow_partial_apply": False,
        "approve_completion": False,
        "items": [
            {
                "hevy_workout_item_id": item["hevy_workout_item_id"],
                "action": "sync",
                "override_true_coach_workout_item_id": None,
                "performed_as": None,
                "order_context": None,
                "omit_reason": None,
            }
            for item in items
        ],
    }


def _decision_validation(plan: dict[str, Any], decisions: dict[str, Any]) -> dict[str, list[str]]:
    blockers = _decision_workout_blockers(plan, decisions)
    decision_items = _decision_items_by_hevy_id(decisions)
    state = DecisionValidationState(
        target_items=_target_items_by_id(plan),
        used_hevy_item_ids={},
        used_target_ids={},
    )

    for item in plan["items"]:
        try:
            mappings = _item_mappings(item, decision_items.get(item["hevy_workout_item_id"], {}))
        except HevyToTrueCoachResultApplyError as error:
            blockers.append(str(error))
            continue
        for position, (selected, decision) in enumerate(mappings):
            # Partition validation has already proved that Sets cannot be reused.
            if position:
                state.used_hevy_item_ids.pop(item["hevy_workout_item_id"], None)
            blockers.extend(_item_decision_blockers(selected, decision, state))

    if decisions.get("approve_completion") and blockers:
        blockers.append("Completion approval is unsafe while result mapping blockers remain")
    return {"blockers": blockers, "warnings": list(plan["warnings"])}


def _validate_apply_request(validation: dict[str, Any], decisions: dict[str, Any]) -> None:
    blockers = validation.get("blockers", [])
    if not blockers:
        return
    if not decisions.get("allow_partial_apply"):
        raise HevyToTrueCoachResultApplyError("; ".join(str(blocker) for blocker in blockers))
    unsafe_blockers = [
        str(blocker) for blocker in blockers if not _is_partial_apply_blocker(str(blocker))
    ]
    if unsafe_blockers:
        raise HevyToTrueCoachResultApplyError("; ".join(unsafe_blockers))


def _is_partial_apply_blocker(blocker: str) -> bool:
    return blocker.startswith(PARTIAL_APPLY_BLOCKER_PREFIXES)


def _decision_workout_blockers(
    plan: dict[str, Any],
    decisions: dict[str, Any],
) -> list[str]:
    blockers = _duplicate_decision_mapping_blockers(decisions)
    if decisions.get("hevy_workout_id") not in (None, plan["workout"]["hevy_workout_id"]):
        blockers.append(
            f"Decisions file is for Hevy Workout {decisions.get('hevy_workout_id')}, "
            f"not {plan['workout']['hevy_workout_id']}"
        )
    return blockers


def _item_decision_blockers(
    item: dict[str, Any],
    decision: dict[str, Any],
    state: DecisionValidationState,
) -> list[str]:
    action = decision.get("action", "sync")
    if action == "omit":
        return _omit_decision_blockers(item, decision)
    if action != "sync":
        return [
            f"Hevy item {item['hevy_workout_item_id']} has unsupported decision action: {action}"
        ]
    if item.get("athlete_notes_review_required") and decision.get("athlete_notes") is None:
        return [f"Hevy item {item['hevy_workout_item_id']} needs explicit athlete_notes review"]
    if decision.get("athlete_notes") is not None and not isinstance(decision["athlete_notes"], str):
        return ["athlete_notes must be a string or null"]
    return _sync_decision_blockers(item, decision, state)


def _omit_decision_blockers(item: dict[str, Any], decision: dict[str, Any]) -> list[str]:
    if str(decision.get("omit_reason") or "").strip():
        return []
    return [f"Hevy item {item['hevy_workout_item_id']} is omitted without a required reason"]


def _sync_decision_blockers(
    item: dict[str, Any],
    decision: dict[str, Any],
    state: DecisionValidationState,
) -> list[str]:
    item_blockers = item["blockers"]
    blockers = [blocker for blocker in item_blockers if not _is_target_mapping_blocker(blocker)]
    target_mapping_blockers = [
        blocker for blocker in item_blockers if _is_target_mapping_blocker(blocker)
    ]
    target_id = _effective_target_id(item, decision)
    if target_id is None:
        return blockers + target_mapping_blockers
    if target_id not in state.target_items:
        return [
            *blockers,
            f"Hevy item {item['hevy_workout_item_id']} maps to unknown "
            f"True Coach Workout Item {target_id}",
        ]
    blockers.extend(_record_mapping_blockers(item["hevy_workout_item_id"], target_id, state))
    return blockers


def _record_mapping_blockers(
    hevy_item_id: int,
    target_id: int,
    state: DecisionValidationState,
) -> list[str]:
    blockers: list[str] = []
    if hevy_item_id in state.used_hevy_item_ids:
        blockers.append(
            f"Hevy item {hevy_item_id} is mapped more than once to True Coach items "
            f"{state.used_hevy_item_ids[hevy_item_id]} and {target_id}"
        )
    state.used_hevy_item_ids[hevy_item_id] = target_id
    state.used_target_ids.setdefault(target_id, []).append(hevy_item_id)
    return blockers


def _duplicate_decision_mapping_blockers(decisions: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    seen: dict[int, int | None] = {}
    for item in _decision_item_rows(decisions):
        if item.get("hevy_workout_item_id") is None:
            continue
        hevy_item_id = int(item["hevy_workout_item_id"])
        target_id = item.get("override_true_coach_workout_item_id")
        target_id = int(target_id) if target_id is not None else None
        if hevy_item_id in seen:
            blockers.append(
                f"Hevy item {hevy_item_id} is mapped more than once to True Coach items "
                f"{seen[hevy_item_id]} and {target_id}"
            )
        seen[hevy_item_id] = target_id
    return blockers
