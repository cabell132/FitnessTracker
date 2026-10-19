"""Interval links select their own strokes and exact summaries for comparison graphs."""

import pytest
from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.database.models.concept2 import Concept2ResultSet
from fitness_tracker.database.models.tracker import Exercise, Sets, Workout, WorkoutItem
from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder
from fitness_tracker.sync_review.cardio_graphs._sources import reviewed_recordings


@pytest.fixture
def interval_review(store):
    document = ResultDocument.parse(
        {
            "id": 123,
            "user_id": 1,
            "type": "skierg",
            "date": "2026-09-17 08:00:00",
            "workout_type": "VariableInterval",
            "distance": 700,
            "time": 1783,
            "workout": {
                "intervals": [
                    {"distance": 400, "time": 1035, "rest_time": 750},
                    {"distance": 300, "time": 748, "rest_time": 0},
                ]
            },
        },
        {
            "data": [
                {"t": 10, "d": 20, "p": 1300, "hr": 120},
                {"t": 1000, "d": 3900, "p": 1300, "hr": 140},
                {"t": 1053, "d": 4028, "p": 9000, "hr": 250},
                {"t": 8, "d": 26, "p": 1250, "hr": 130},
                {"t": 736, "d": 2956, "p": 1250, "hr": 150},
                {"t": 764, "d": 3018, "p": 9000, "hr": 250},
            ]
        },
    )
    plan = {
        "workout": {"hevy_workout_id": "test"},
        "items": [
            {
                "hevy_workout_item_id": 20,
                "name": "SkiErg",
                "formatter": "distance_duration",
                "sets": [
                    {"index": 0, "duration_seconds": 74.8, "distance_meters": 300},
                    {"index": 1, "duration_seconds": 103.5, "distance_meters": 400},
                ],
            }
        ],
    }
    with store.unit_of_work() as tx:
        tx.concept2.upsert(document)
        exercise = Exercise(name="SkiErg")
        tx.session.add(exercise)
        workout = Workout(title="Intervals")
        tx.session.add(workout)
        tx.session.flush()
        item = WorkoutItem(
            workout_id=workout.id, position=0, exercise_id=exercise.id, hevy_app_id=20
        )
        tx.session.add(item)
        tx.session.flush()
        sources = tx.session.query(Concept2ResultSet).order_by(Concept2ResultSet.position).all()
        for source in sources:
            target = Sets(workout_item_id=item.id, index=1 - source.position, type="normal")
            tx.session.add(target)
            tx.session.flush()
            source.tracker_set_id = target.id
            source.measurements_authoritative = True
        review = reviewed_recordings(tx.session, plan)
    return review


def test_interval_links_use_source_position_not_tracker_index(interval_review, tmp_path):
    review = interval_review
    assert review.skipped == []
    efforts = sorted(review.efforts, key=lambda e: e.index)
    assert [(e.distance, e.seconds) for e in efforts] == [(300, 74.8), (400, 103.5)]
    assert [e.samples.smooth.tolist() for e in efforts] == [[125, 125], [130, 130]]
    result = CardioGraphBuilder(
        lambda _: pytest.fail("Concept2 HR should be used")
    ).build_recordings(review, tmp_path)
    assert result["skipped"] == []
    assert len(result["graphs"]) == 1
    assert result["graphs"][0]["kind"] == "concept2_comparison"
    assert [
        (s["set_index"], s["max_bpm"], s["source"]) for s in result["graphs"][0]["heart_rate"]
    ] == [(0, 150, "concept2"), (1, 140, "concept2")]
