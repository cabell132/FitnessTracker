"""Resolve whole-item targets and validated cardio Set partitions."""

from __future__ import annotations
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, StrictInt, TypeAdapter, ValidationError
from fitness_tracker.sync_review.hevy.models import HevyToTrueCoachResultApplyError


def _decision_items_by_hevy_id(decisions: dict[str, Any]) -> dict[int, dict[str, Any]]:
    indexed_items: dict[int, dict[str, Any]] = {}
    for item in _decision_item_rows(decisions):
        if item.get("hevy_workout_item_id") is not None:
            indexed_items[int(item["hevy_workout_item_id"])] = item
    return indexed_items


def _decision_item_rows(decisions: dict[str, Any]) -> list[dict[str, Any]]:
    items = decisions.get("items", [])
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _effective_target_id(item: dict[str, Any], decision: dict[str, Any]) -> int | None:
    override = decision.get("override_true_coach_workout_item_id")
    if override is not None:
        return int(override)
    target = item.get("target")
    if target is not None:
        return int(target["true_coach_workout_item_id"])
    candidates = item.get("candidates", [])
    if item.get("target_inferred_from_sets_reps") and len(candidates) == 1:
        return int(candidates[0]["true_coach_workout_item_id"])
    return None


def _is_target_mapping_blocker(blocker: str) -> bool:
    return blocker.startswith(
        ("Missing True Coach Workout Item link", "Ambiguous True Coach target")
    )


def _target_items_by_id(plan: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {
        item["true_coach_workout_item_id"]: item
        for item in plan.get("target_items", [])
        if item is not None
    }


class _SetMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    set_indices: list[StrictInt] = Field(min_length=1)
    true_coach_workout_item_id: StrictInt


def _item_mappings(
    item: dict[str, Any], decision: dict[str, Any]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    if decision.get("set_mappings") is None:
        return [(item, decision)]
    prefix = f"Hevy item {item['hevy_workout_item_id']} Set mappings"
    if (
        item.get("formatter") != "distance_duration"
        or decision.get("action", "sync") != "sync"
        or decision.get("override_true_coach_workout_item_id") is not None
    ):
        msg = f"{prefix} require cardio Sets, sync action and no whole-item override"
        raise HevyToTrueCoachResultApplyError(msg)
    try:
        partitions = TypeAdapter(list[_SetMapping]).validate_python(decision["set_mappings"])
    except ValidationError as error:
        msg = f"{prefix} require Set index lists and integer targets: {error}"
        raise HevyToTrueCoachResultApplyError(msg) from error
    _validate_set_partition(item, partitions)
    return [
        (
            _select_cardio_sets(item, set(partition.set_indices)),
            {
                **decision,
                "set_mappings": None,
                "override_true_coach_workout_item_id": partition.true_coach_workout_item_id,
            },
        )
        for partition in partitions
    ]


def _validate_set_partition(item: dict[str, Any], partitions: list[_SetMapping]) -> None:
    indices = [index for partition in partitions for index in partition.set_indices]
    expected = {row["index"] for row in item["sets"]}
    if not partitions or len(indices) != len(set(indices)) or set(indices) != expected:
        msg = f"Hevy item {item['hevy_workout_item_id']} Set mappings must include every performed Set exactly once"
        raise HevyToTrueCoachResultApplyError(msg)
    targets = [partition.true_coach_workout_item_id for partition in partitions]
    if len(targets) != len(set(targets)):
        msg = "Set mappings repeat a target; combine its Set indices"
        raise HevyToTrueCoachResultApplyError(msg)


def _select_cardio_sets(item: dict[str, Any], indices: set[int]) -> dict[str, Any]:
    # Distance/time formatters emit one line per Set, followed by the timing legend.
    # Select those already-rendered lines to preserve exact Concept2 values and annotations.
    lines = str(item["proposed_result_text"]).splitlines()
    if len(lines) < len(item["sets"]):
        msg = "Set mappings have missing formatted Set results"
        raise HevyToTrueCoachResultApplyError(msg)
    selected_lines = [
        line for row, line in zip(item["sets"], lines, strict=False) if row["index"] in indices
    ]
    selected_lines.extend(lines[len(item["sets"]) :])
    return {
        **item,
        "sets": [row for row in item["sets"] if row["index"] in indices],
        "proposed_result_text": "\n".join(selected_lines),
    }
