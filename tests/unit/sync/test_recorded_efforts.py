"""Validation of recorded efforts, without rendering charts."""

import pandas as pd
import pytest
from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.sync_review.cardio_graphs._recordings import RecordedEffort, RecordingReview


@pytest.fixture
def recordings():
    plan = {"workout": {"hevy_workout_id": "session"}, "items": []}
    review = RecordingReview(plan)
    for item_id, machine in enumerate(("bike", "skierg", "rower"), start=1):
        item = {
            "hevy_workout_item_id": item_id,
            "name": machine,
            "superset_id": 1,
            "formatter": "distance_duration",
            "sets": [],
        }
        for index in range(3):
            start = pd.Timestamp("2026-09-08T06:01:00Z") + pd.Timedelta(
                minutes=4 * (index * 3 + item_id - 1)
            )
            end = start + pd.Timedelta(seconds=120)
            distance = 1000 if machine == "bike" else 500
            document = ResultDocument.parse(
                {
                    "id": item_id * 10 + index,
                    "user_id": 1,
                    "type": machine,
                    "workout_type": "FixedDistanceSplits",
                    "date": "2026-09-08 07:00:00",
                    "distance": distance,
                    "time": 1200,
                },
                {
                    "data": [
                        {"t": t, "p": 1200, "d": round(distance * t / 120)} for t in (10, 600, 1200)
                    ]
                },
            )
            review.efforts.append(RecordedEffort(item_id, index, document, (start, end)))
            item["sets"].append({"index": index})
        plan["items"].append(item)
        review.linked_item_ids.add(item_id)
    return review


@pytest.mark.parametrize(
    "change", [{"workout_type": "FixedTimeInterval"}, {"time": 0}, {"distance": 0}]
)
def test_unsupported_recordings_are_rejected(recordings, change):
    source = recordings.efforts[0]
    document = ResultDocument.parse(
        source.document.raw_result | change, source.document.raw_strokes
    )
    with pytest.raises(ValueError, match=r"continuous|positive"):
        RecordedEffort(source.item_id, source.index, document, source.interval)


def test_brief_stroke_pace_spike_is_smoothed_for_display(recordings):
    source = recordings.efforts[0]
    strokes = [
        {"t": second * 10, "d": second * 80, "p": 1400 if 20 <= second < 30 else 1200}
        for second in range(61)
    ]
    document = ResultDocument.parse(source.document.raw_result, {"data": strokes})
    effort = RecordedEffort(source.item_id, source.index, document, source.interval)

    assert effort.samples.loc[effort.samples.seconds.eq(25), "pace"].item() == 140
    assert effort.samples.loc[effort.samples.seconds.eq(25), "smooth"].item() == 120
