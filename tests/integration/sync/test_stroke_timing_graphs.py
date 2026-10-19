"""Stroke estimates adjust graph timing while preserving Concept2 source readings."""

from datetime import UTC, datetime, timedelta
from copy import deepcopy

import pytest
import pandas as pd
from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.database.models.concept2 import Concept2ResultSet
from fitness_tracker.database.models.tracker import Exercise, Sets, Workout, WorkoutItem
from fitness_tracker.apis.concept2.timing import (
    StrokeTimingSelection,
    estimate_stroke_timing,
    timing_fingerprint,
)
from fitness_tracker.sync_review.cardio_graphs._charts import _effort_duration
from fitness_tracker.sync_review.cardio_graphs._recordings import (
    RecordedEffort,
    concept2_heart_rate,
)
from fitness_tracker.sync_review.cardio_graphs._sources import reviewed_recordings

_FINISH = datetime(2026, 10, 2, 12, 3, tzinfo=UTC)
_WORKOUT_START = datetime(2026, 10, 2, 12, 0, tzinfo=UTC)
_WORKOUT_END = datetime(2026, 10, 2, 12, 4, tzinfo=UTC)


def _document() -> ResultDocument:
    return ResultDocument.parse(
        {
            "id": 99123,
            "user_id": 1,
            "type": "rower",
            "date": "2026-10-02 12:03:00",
            "workout_type": "FixedDistanceInterval",
            "distance": 1000,
            "time": 2000,
            "rest_time": 500,
            "workout": {
                "intervals": [
                    {"type": "distance", "distance": 500, "time": 1000, "rest_time": 500},
                    {"type": "distance", "distance": 500, "time": 1000, "rest_time": 0},
                ]
            },
        },
        {
            "data": [
                {"t": 10, "d": 20, "p": 1000, "hr": 120},
                {"t": 500, "d": 2500, "p": 1000, "hr": 130},
                {"t": 1000, "d": 5000, "p": 1000, "hr": 140},
                {"t": 50, "d": 20, "p": 1100, "hr": 130},
                {"t": 540, "d": 2500, "p": 1100, "hr": 150},
                {"t": 1000, "d": 5000, "p": 1100, "hr": 160},
            ]
        },
    )


def _estimate(document: ResultDocument):
    return estimate_stroke_timing(
        document,
        1,
        StrokeTimingSelection(
            reference_position=0,
            source_fingerprint=timing_fingerprint(document),
        ),
    )


def test_recorded_effort_uses_estimate_for_chart_time_and_rebases_samples():
    document = _document()
    original_strokes = deepcopy(document.raw_strokes)
    finish = datetime(2026, 10, 2, 12, 3, tzinfo=UTC)
    start = finish - timedelta(seconds=100)
    effort = RecordedEffort(
        20,
        0,
        document,
        (start, finish),
        position=1,
        duration_estimate=_estimate(document),
    )

    assert effort.duration_is_estimated
    assert effort.seconds == 96
    assert effort.average == 96
    assert effort.samples.seconds.tolist() == [1, 50, 96]
    assert _effort_duration(effort) == "≈1:36.0 total"
    trace = concept2_heart_rate(effort)
    assert trace is not None
    assert trace.samples.index[0] == start + pd.Timedelta(seconds=1)
    assert document.raw_strokes == original_strokes


def test_unestimated_effort_keeps_the_recorded_summary_and_sample_times():
    effort = RecordedEffort(20, 0, _document(), None, position=1)

    assert not effort.duration_is_estimated
    assert effort.seconds == 100
    assert effort.average == 100
    assert effort.samples.seconds.tolist() == [5, 54, 100]
    assert _effort_duration(effort) == "1:40.0 total"


def test_estimate_cannot_be_forged_or_reused_for_a_different_recording():
    document = _document()
    changed = _estimate(document).model_copy(update={"duration_tenths": 1})

    with pytest.raises(ValueError, match="differs from its current source"):
        RecordedEffort(20, 0, document, None, position=1, duration_estimate=changed)


def test_distance_reset_segments_interval_when_late_stroke_time_keeps_rising():
    source = _document()
    raw_result = deepcopy(source.raw_result)
    strokes = deepcopy(source.raw_strokes)
    strokes["data"][2]["t"] = 900
    strokes["data"][3]["t"] = 950
    strokes["data"][4]["t"] = 975
    document = ResultDocument.parse(raw_result, strokes)
    estimate = _estimate(document)

    effort = RecordedEffort(20, 0, document, None, position=1, duration_estimate=estimate)

    assert estimate.removed_idle_tenths == 940
    assert effort.seconds == 6
    assert effort.samples.seconds.tolist() == [1, 3.5, 6]
    assert effort.samples.distance.tolist() == [2, 250, 500]


def test_time_reset_still_segments_when_stroke_distance_is_unavailable():
    source = _document()
    raw_result = deepcopy(source.raw_result)
    strokes = deepcopy(source.raw_strokes)
    for stroke in strokes["data"]:
        stroke.pop("d")
    document = ResultDocument.parse(raw_result, strokes)

    effort = RecordedEffort(20, 0, document, None, position=1)

    assert effort.samples.seconds.tolist() == [5, 54, 100]
    assert effort.samples.distance.isna().all()


def _reviewed_recordings(store, document: ResultDocument):
    estimate = _estimate(document)
    plan = {
        "workout": {
            "hevy_workout_id": "stroke-timing",
            "start_time": _WORKOUT_START.timestamp(),
            "end_time": _WORKOUT_END.timestamp(),
        },
        "items": [
            {
                "hevy_workout_item_id": 20,
                "name": "RowErg",
                "formatter": "distance_duration",
                "sets": [
                    {
                        "index": 0,
                        "source_set_id": "hevy-set-1",
                        "completed_at": _FINISH.isoformat(),
                        "duration_seconds": 96,
                        "distance_meters": 500,
                    }
                ],
            }
        ],
    }
    with store.unit_of_work() as tx:
        tx.concept2.upsert(document)
        exercise = Exercise(name="RowErg")
        tx.session.add(exercise)
        workout = Workout(title="Rowing circuit")
        tx.session.add(workout)
        tx.session.flush()
        item = WorkoutItem(
            workout_id=workout.id, position=0, exercise_id=exercise.id, hevy_app_id=20
        )
        tx.session.add(item)
        source = tx.session.query(Concept2ResultSet).filter_by(position=1).one()
        target = Sets(
            workout_item_id=item.id,
            index=0,
            type="normal",
            duration_seconds=estimate.duration_tenths / 10,
            distance_meters=500,
        )
        tx.session.add(target)
        tx.session.flush()
        source.tracker_set = target
        source.measurements_authoritative = True
        review = reviewed_recordings(tx.session, plan)
    return review


def test_reviewed_source_uses_estimate_and_preserves_finish(store):
    document = _document()
    review = _reviewed_recordings(store, document)

    assert review.skipped == []
    effort = review.efforts[0]
    assert effort.seconds == 96
    assert effort.interval is not None
    assert effort.interval[1] == _FINISH
    assert effort.interval[0] == _FINISH - timedelta(seconds=96)
