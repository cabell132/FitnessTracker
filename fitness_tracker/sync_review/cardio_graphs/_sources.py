"""Load authoritative Concept2 recordings for reviewed comparison and superset graphs."""

from datetime import timedelta
from typing import Any
import pandas as pd
from sqlalchemy.orm import Session
from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.database.models.tracker import Sets, WorkoutItem
from fitness_tracker.sync_review.cardio_graphs import _interval
from fitness_tracker.sync_review.cardio_graphs._recordings import RecordedEffort, RecordingReview


def reviewed_recordings(session: Session, plan: dict[str, Any]) -> RecordingReview:
    """Load matched recordings using the authoritative source interval position.

    Args:
        session (Session): Database holding authoritative links.
        plan (dict[str, Any]): Performed Sets with selected completion times.

    Returns:
        RecordingReview: Validated recordings, linked items and explicit omissions.
    """
    review = RecordingReview(plan)
    for item in plan["items"]:
        rows = (
            session.query(Concept2Result, Concept2ResultSet, Sets)
            .join(Concept2ResultSet, Concept2ResultSet.result_id == Concept2Result.id)
            .join(Sets, Sets.id == Concept2ResultSet.tracker_set_id)
            .join(WorkoutItem, WorkoutItem.id == Sets.workout_item_id)
            .filter(
                WorkoutItem.hevy_app_id == item["hevy_workout_item_id"],
                Concept2ResultSet.measurements_authoritative.is_(True),
            )
            .all()
        )
        for result, source, target in rows:
            _add_recording(review, item, (result, source, target))
    return review


def _add_recording(
    review: RecordingReview,
    item: dict[str, Any],
    row: tuple[Concept2Result, Concept2ResultSet, Sets],
) -> None:
    result, source, target = row
    item_id = item["hevy_workout_item_id"]
    review.linked_item_ids.add(item_id)
    identity = {"hevy_workout_item_id": item_id, "set_index": target.index, "kind": "concept2_pace"}
    try:
        planned = next(s for s in item["sets"] if s["index"] == target.index)
        document = ResultDocument.parse(result.raw_result, result.raw_strokes)
        try:
            interval = _interval(review.plan["workout"], planned)
        except ValueError:
            interval = None  # Pace comparison remains useful without reliable wall-clock alignment.
        effort = RecordedEffort(
            item_id,
            target.index,
            document,
            interval,
            position=source.position,
            duration_estimate=source.duration_estimate,
        )
        effort.interval = _recording_interval(interval, effort)
        _verify_measurements(planned, effort)
        review.efforts.append(effort)
    except (ValueError, StopIteration) as error:
        review.skipped.append({**identity, "reason": str(error) or "Linked Set absent from review"})


def _recording_interval(
    interval: tuple[pd.Timestamp, pd.Timestamp] | None, effort: RecordedEffort
) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    if interval is None or not effort.duration_is_estimated:
        return interval
    # Preserve the selected finish; the estimated duration moves only its start.
    return interval[1] - timedelta(seconds=effort.seconds), interval[1]


def _verify_measurements(planned: dict[str, Any], effort: RecordedEffort) -> None:
    if (
        planned["duration_seconds"] != effort.seconds
        or planned["distance_meters"] != effort.distance
    ):
        msg = "Linked Set measurements differ from the linked recording effort"
        raise ValueError(msg)
