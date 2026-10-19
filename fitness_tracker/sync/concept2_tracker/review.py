"""Project explicitly reconciled Concept2 measurements into a True Coach review."""

from typing import Any
from datetime import UTC

from sqlalchemy.orm import Session

from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.database.models.tracker import Sets, WorkoutItem
from fitness_tracker.database.uow.concept2 import Concept2ReviewRequiredError
from fitness_tracker.sync_review.hevy_to_true_coach_result_formatters import calculate_pace


def apply_concept2_measurements(session: Session, plan: dict[str, Any]) -> None:
    """Overlay measured work after validating and annotating the original Hevy snapshot.

    Args:
        session (Session): Current review transaction.
        plan (dict[str, Any]): Mutable reviewed results with original Hevy set annotations.

    Raises:
        Concept2ReviewRequiredError: If linked evidence no longer matches the reviewed exercise.
    """
    for item in plan["items"]:
        rows = (
            session.query(Concept2ResultSet, Sets, Concept2Result, WorkoutItem)
            .join(Sets, Sets.id == Concept2ResultSet.tracker_set_id)
            .join(Concept2Result, Concept2Result.id == Concept2ResultSet.result_id)
            .join(WorkoutItem, WorkoutItem.id == Sets.workout_item_id)
            .filter(
                WorkoutItem.hevy_app_id == item["hevy_workout_item_id"],
                Concept2ResultSet.measurements_authoritative.is_(True),
            )
            .all()
        )
        if not rows:
            continue
        if item["formatter"] != "distance_duration":
            msg = "Concept2 target is no longer a distance/time exercise."
            raise Concept2ReviewRequiredError(msg)
        lines = item["proposed_result_text"].splitlines()
        for source, target, result, tracker_item in rows:
            position, measured = _matched_set(item, target, (source, result, tracker_item))
            _overlay_measurements(source, result, measured)
            # Keep original logging evidence separately from authoritative completion.
            suffix = _completion_suffix(target, measured, (plan, lines[position]))
            minutes, tenths = divmod(source.effective_duration_tenths, 600)
            duration = (f"{minutes} min " if minutes else "") + f"{tenths / 10:g} sec"
            pace = calculate_pace(source.distance_meters, source.effective_duration_tenths / 10)
            lines[position] = f"{source.distance_meters}m in {duration} @{pace}"
            if source.duration_estimate is not None:
                lines[position] += " (estimated from first stroke; clock timing approximate)"
            if suffix:
                lines[position] += f" — {suffix}"
        item["proposed_result_text"] = "\n".join(lines).strip()


def _overlay_measurements(
    source: Concept2ResultSet, result: Concept2Result, measured: dict[str, Any]
) -> None:
    measured["hevy_measurements"] = {
        "distance_meters": measured["distance_meters"],
        "duration_seconds": measured["duration_seconds"],
    }
    measured["distance_meters"] = source.distance_meters
    measured["duration_seconds"] = source.effective_duration_tenths / 10
    measured["measurement_source"] = {
        "provider": "concept2",
        "result_id": result.source_result_id,
        "result_set_id": source.id,
        "monitor_serial_number": result.monitor_serial_number,
    }
    if source.duration_estimate is not None:
        measured["measurement_source"]["duration_estimate"] = source.duration_estimate.model_dump(
            mode="json"
        )
        measured["measurement_source"]["recorded_duration_seconds"] = source.duration_tenths / 10


def _matched_set(
    item: dict[str, Any],
    target: Sets,
    evidence: tuple[Concept2ResultSet, Concept2Result, WorkoutItem],
) -> tuple[int, dict[str, Any]]:
    source, result, tracker_item = evidence
    matches = [(i, row) for i, row in enumerate(item["sets"]) if row["index"] == target.index]
    if len(matches) != 1:
        msg = "Concept2 effort is missing from Hevy review."
        raise Concept2ReviewRequiredError(msg)
    position, measured = matches[0]
    if (
        tracker_item.exercise_id,
        tracker_item.equipment_id,
        measured["distance_meters"],
    ) != (result.exercise_id, result.equipment_id, source.distance_meters):
        msg = "Concept2 evidence conflicts with Hevy review."
        raise Concept2ReviewRequiredError(msg)
    return position, measured


def _completion_suffix(
    target: Sets, measured: dict[str, Any], context: tuple[dict[str, Any], str]
) -> str:
    plan, line = context
    suffix = line.partition(" — ")[2]
    if target.completion_source in {"concept2", "hevy"} and target.completed_at is not None:
        completed = (
            target.completed_at.replace(tzinfo=UTC)
            if target.completed_at.tzinfo is None
            else target.completed_at
        )
        measured["hevy_completed_at"] = measured.get("completed_at")
        measured["completed_at"] = completed.isoformat()
        measured["completion_source"] = target.completion_source
        if plan["workout"].get("start_time") is not None:
            elapsed = int(completed.timestamp() - plan["workout"]["start_time"])
            if elapsed < 0 or completed.timestamp() > plan["workout"]["end_time"]:
                msg = "Reconciled completion lies outside Workout"
                raise Concept2ReviewRequiredError(msg)
            suffix = f"@{elapsed // 60}:{elapsed % 60:02d}"
            if measured.get("rpe") is not None:
                suffix += f" · RPE {measured['rpe']:g}"
    return suffix
