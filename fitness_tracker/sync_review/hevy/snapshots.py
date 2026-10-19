"""Join matching Hevy website Set identity and metadata onto Result plans."""

from __future__ import annotations
from datetime import UTC
from math import isfinite
from typing import Any, cast
from fitness_tracker.apis.hevy_app.types import Set as HevySet
from fitness_tracker.apis.hevy_app.web.models import WebExercise, WebSet, WebWorkout
from fitness_tracker.database.models.hevy_app import HevyAppWorkout, HevyAppWorkoutItem, HevyAppSets
from fitness_tracker.sync_review.hevy.formatters import format_annotated_result


def _annotate_results(
    plan: dict[str, Any], workout: HevyAppWorkout, rich_workout: WebWorkout | None
) -> None:
    # Public API rows have no website set IDs. Require the entire ordered
    # exercise/set structure and performed measurements to agree before joining.
    if rich_workout is not None and not _matching_snapshot(workout, rich_workout):
        plan["warnings"].append(
            "Hevy website snapshot differs from local performed sets; refresh before syncing metadata"
        )
        rich_workout = None
    for position, item in enumerate(plan["items"]):
        sources = (
            sorted(rich_workout.exercises[position].sets, key=lambda row: row.index)
            if rich_workout
            else [None] * len(item["sets"])
        )
        annotations = [
            _set_annotation(
                set_,
                source,
                timing=_completion_annotation(source, rich_workout, plan["warnings"])
                if source is not None and rich_workout is not None
                else "",
            )
            for set_, source in zip(item["sets"], sources, strict=True)
        ]
        if item["formatter"] and any(annotations):
            local_sets = _sort_sets(_sort_items(workout)[position])
            item["proposed_result_text"] = format_annotated_result(
                item["formatter"], cast(list[HevySet], local_sets), annotations
            )
    if rich_workout is not None:
        plan["workout"]["start_time"] = rich_workout.start_time
        plan["workout"]["end_time"] = rich_workout.end_time


def _matching_snapshot(workout: HevyAppWorkout, rich: WebWorkout) -> bool:
    if workout.id != rich.id:
        return False
    for boundary in ("start_time", "end_time"):
        local_time = getattr(workout, boundary)
        if local_time is None:
            return False
        if local_time.tzinfo is None:
            local_time = local_time.replace(tzinfo=UTC)
        if int(local_time.timestamp()) != getattr(rich, boundary):
            return False
    items = _sort_items(workout)
    return len(items) == len(rich.exercises) and all(
        _matching_exercise(item, exercise)
        for item, exercise in zip(items, rich.exercises, strict=True)
    )


def _matching_exercise(item: HevyAppWorkoutItem, exercise: WebExercise) -> bool:
    if item.exercise_id != exercise.exercise_template_id:
        return False
    sets = _sort_sets(item)
    if len(sets) != len(exercise.sets):
        return False
    for local, source in zip(sets, sorted(exercise.sets, key=lambda row: row.index), strict=True):
        if local.index != source.index or local.type != source.indicator:
            return False
        if any(
            getattr(local, key) != getattr(source, key)
            for key in ("weight_kg", "reps", "distance_meters", "duration_seconds")
        ):
            return False
    return True


def _set_annotation(
    set_: dict[str, Any],
    source: WebSet | None,
    *,
    timing: str,
) -> str:
    parts: list[str] = []
    if source is not None:
        set_["source_set_id"] = source.id
        set_["completed_at"] = source.completed_at.isoformat() if source.completed_at else None
        set_["rpe"] = source.rpe
    if timing:
        parts.append(timing)
    rpe = set_["rpe"]
    if rpe is not None and isfinite(rpe) and 0 <= rpe <= 10:
        parts.append(f"RPE {rpe:g}")

    return " · ".join(parts)


def _completion_annotation(source: WebSet, workout: WebWorkout, warnings: list[str]) -> str:
    if source.completed_at is None:
        return ""
    completed = source.completed_at.timestamp()
    if not workout.start_time <= completed <= workout.end_time:
        warnings.append(f"Set {source.id} completion lies outside the Workout")
        return ""
    minutes, seconds = divmod(int(completed - workout.start_time), 60)
    return f"@{minutes}:{seconds:02d}"


def _sort_items(workout: HevyAppWorkout) -> list[HevyAppWorkoutItem]:
    return sorted(workout.workout_items, key=lambda row: (row.index, row.id))


def _sort_sets(item: HevyAppWorkoutItem) -> list[HevyAppSets]:
    return sorted(item.sets, key=lambda row: row.index)
