from datetime import UTC, datetime

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.sync.concept2_tracker.matching import match_recordings


def test_matches_recording_with_distance_discrepancy_and_exact_finish():
    end = datetime(2026, 9, 16, 8, tzinfo=UTC)
    workout = WebWorkout(
        id="h",
        name="Row",
        start_time=int(end.timestamp()) - 600,
        end_time=int(end.timestamp()) + 120,
        exercises=[
            {
                "id": "e",
                "exercise_template_id": "0222DB42",
                "title": "Rowing Machine",
                "sets": [
                    {
                        "id": "s",
                        "index": 0,
                        "indicator": "normal",
                        "distance_meters": 990,
                        "duration_seconds": 240,
                        "completed_at": end,
                    }
                ],
            }
        ],
    )
    document = ResultDocument.parse(
        {
            "id": 1,
            "user_id": 2,
            "type": "rower",
            "workout_type": "FixedDistanceSplits",
            "date": "2026-09-16 08:00:00",
            "date_utc": "2026-09-16 08:00:00",
            "distance": 1000,
            "time": 2405,
        }
    )
    plan = match_recordings(workout, [document])
    assert plan[0].selected == "1:0"
    assert plan[0].candidates[0].duration_seconds == 240.5
    assert plan[0].candidates[0].completed_at == end


def test_interval_finishes_include_intervening_rest():
    from fitness_tracker.sync.concept2_tracker.matching import recorded_efforts

    document = ResultDocument.parse(
        {
            "id": 1,
            "user_id": 2,
            "type": "rower",
            "workout_type": "FixedDistanceInterval",
            "date": "2026-09-16 08:00:00",
            "date_utc": "2026-09-16 08:00:00",
            "distance": 2000,
            "time": 4800,
            "workout": {
                "intervals": [
                    {"distance": 1000, "time": 2400, "rest_time": 600},
                    {"distance": 1000, "time": 2400, "rest_time": 0},
                ]
            },
        }
    )
    records = recorded_efforts(document)
    assert records[0].completed_at == datetime(2026, 9, 16, 7, 55, tzinfo=UTC)
    assert records[1].completed_at == datetime(2026, 9, 16, 8, tzinfo=UTC)


def test_reversed_effort_order_requires_review_even_when_measurements_match():
    from tests.unit.apis.hevy_app.test_workout_metadata import rich_workout

    workout = WebWorkout.model_validate(rich_workout())
    exercise = workout.exercises[0]
    exercise.title = "Rowing Machine"
    first = exercise.sets[0]
    first.distance_meters, first.duration_seconds = 200, 50
    first.completed_at = datetime(2026, 1, 1, 0, 30, tzinfo=UTC)
    second = first.model_copy(
        update={
            "id": "second",
            "index": 1,
            "distance_meters": 400,
            "duration_seconds": 100,
            "completed_at": datetime(2026, 1, 1, 0, 28, tzinfo=UTC),
        }
    )
    exercise.sets.append(second)
    documents = [
        ResultDocument.parse(
            {
                "id": key,
                "user_id": 2,
                "type": "rower",
                "workout_type": "FixedDistanceSplits",
                "date": date,
                "date_utc": date,
                "distance": distance,
                "time": duration,
            }
        )
        for key, date, distance, duration in [
            (1, "2026-01-01 00:30:00", 200, 500),
            (2, "2026-01-01 00:28:00", 400, 1000),
        ]
    ]
    matches = match_recordings(workout, documents)
    assert all(match.selected is None and "order conflicts" in match.reason for match in matches)
