from __future__ import annotations

import pytest

from fitness_tracker.apis.hevy_app.workouts import HevyAppWorkouts
from fitness_tracker.apis.hevy_app.types import Exercise, Set, Workout


class FakeSession:
    def __init__(self) -> None:
        self.calls = []

    def make_request(self, **kwargs):
        self.calls.append(kwargs)
        return {"workout": [_workout_payload("w1")]}


def test_update_workout_requires_web_session_without_public_fallback() -> None:
    session = FakeSession()
    client = HevyAppWorkouts(session=session)
    workout = Workout(**_workout_payload("w1"))

    with pytest.raises(ValueError, match="web session"):
        client.update_workout("w1", workout)

    assert session.calls == []


def _workout_payload(workout_id: str) -> dict:
    return {
        "id": workout_id,
        "title": "Workout",
        "description": "",
        "start_time": "2026-01-01T00:00:00Z",
        "end_time": "2026-01-01T01:00:00Z",
        "updated_at": "2026-01-01T01:00:00Z",
        "created_at": "2026-01-01T00:00:00Z",
        "exercises": [
            Exercise(
                index=0,
                title="Exercise",
                notes="",
                exercise_template_id="template",
                superset_id=None,
                sets=[
                    Set(
                        index=0,
                        type="normal",
                        weight_kg=10,
                        reps=10,
                        distance_meters=None,
                        duration_seconds=None,
                        rpe=None,
                    )
                ],
            ).model_dump()
        ],
    }
