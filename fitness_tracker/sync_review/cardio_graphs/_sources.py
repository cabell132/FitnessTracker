"""Load authoritative Concept2 recordings for reviewed comparison and superset graphs."""

from typing import Any
from sqlalchemy.orm import Session
from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.database.models.tracker import Sets, WorkoutItem
from fitness_tracker.sync_review.cardio_graphs import _interval
from fitness_tracker.sync_review.cardio_graphs._recordings import RecordedEffort, RecordingReview


def reviewed_recordings(session: Session, plan: dict[str, Any]) -> RecordingReview:
    """Load matched continuous recordings without promoting unsupported intervals.

    Args:
        session (Session): Database holding authoritative links.
        plan (dict[str, Any]): Performed Sets with selected completion times.

    Returns:
        RecordingReview: Validated recordings, linked items and explicit omissions.
    """
    review = RecordingReview(plan)
    for item in plan["items"]:
        rows = (
            session.query(Concept2Result, Sets)
            .join(Concept2ResultSet, Concept2ResultSet.result_id == Concept2Result.id)
            .join(Sets, Sets.id == Concept2ResultSet.tracker_set_id)
            .join(WorkoutItem, WorkoutItem.id == Sets.workout_item_id)
            .filter(
                WorkoutItem.hevy_app_id == item["hevy_workout_item_id"],
                Concept2ResultSet.measurements_authoritative.is_(True),
            )
            .all()
        )
        for result, target in rows:
            _add_recording(review, item, (result, target))
    return review


def _add_recording(
    review: RecordingReview, item: dict[str, Any], row: tuple[Concept2Result, Sets]
) -> None:
    result, target = row
    item_id = item["hevy_workout_item_id"]
    review.linked_item_ids.add(item_id)
    identity = {"hevy_workout_item_id": item_id, "set_index": target.index, "kind": "concept2_pace"}
    try:
        planned = next(s for s in item["sets"] if s["index"] == target.index)
        document = ResultDocument.parse(result.raw_result, result.raw_strokes)
        _verify_measurements(planned, document)
        try:
            interval = _interval(review.plan["workout"], planned)
        except ValueError:
            interval = None  # Pace comparison remains useful without reliable wall-clock alignment.
        review.efforts.append(RecordedEffort(item_id, target.index, document, interval))
    except (ValueError, StopIteration) as error:
        review.skipped.append({**identity, "reason": str(error) or "Linked Set absent from review"})


def _verify_measurements(planned: dict[str, Any], document: ResultDocument) -> None:
    if (
        planned["duration_seconds"] != document.result.time / 10
        or planned["distance_meters"] != document.result.distance
    ):
        msg = "Linked Set measurements differ from the continuous recording"
        raise ValueError(msg)
