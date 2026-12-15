"""Regression coverage for historical workout edits at the HTTP boundary."""

from copy import deepcopy

import pytest

from fitness_tracker.apis.hevy_app.types import Workout
from fitness_tracker.apis.hevy_app.workouts import HevyAppWorkouts
from tests.unit.apis.hevy_app.test_workouts import _workout_payload


def rich_workout():
    return {
        "id": "w1",
        "name": "Workout",
        "description": "",
        "start_time": 1767225600,
        "end_time": 1767229200,
        "updated_at": "2026-01-01T01:00:00Z",
        "created_at": "2026-01-01T00:00:00Z",
        "is_private": True,
        "apple_watch": True,
        "wearos_watch": False,
        "is_biometrics_public": False,
        "include_warmup_sets": True,
        "media": [],
        "gym": {"type": "commercial", "gym_id": "gym"},
        "exercises": [
            {
                "id": "exercise-old",
                "title": "Historical title",
                "exercise_template_id": "template",
                "notes": "",
                "superset_id": None,
                "rest_seconds": 120,
                "volume_doubling_enabled": True,
                "sets": [
                    {
                        "id": "set-old",
                        "index": 0,
                        "indicator": "normal",
                        "weight_kg": 10,
                        "reps": 10,
                        "rpe": None,
                        "distance_meters": None,
                        "duration_seconds": None,
                        "custom_metric": 0,
                        "completed_at": "2026-01-01T00:30:00.117Z",
                        "geospatial_data": None,
                    }
                ],
            }
        ],
    }


class Session:
    def __init__(self, *, web=False, drop_timestamp=False):
        self.web = web
        self.drop_timestamp = drop_timestamp
        self.calls = []
        self.rich = rich_workout()
        self.public = _workout_payload("w1")

    def make_request(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["method"] == "PUT":
            if self.web:
                update = kwargs["json"]["workoutUpdate"]
                for exercise, updated in zip(
                    self.rich["exercises"], update["exercises"], strict=True
                ):
                    exercise.update(
                        {
                            k: v
                            for k, v in updated.items()
                            if k not in ["sets", "rest_timer_seconds"]
                        }
                    )
                    exercise["rest_seconds"] = updated["rest_timer_seconds"]
                    for row, new in zip(exercise["sets"], updated["sets"], strict=True):
                        row.update({k: v for k, v in new.items() if k != "type"})
                        row["indicator"] = new["type"]
                        row["id"] = "regenerated"
                        if self.drop_timestamp:
                            row["completed_at"] = None
                return None
            return {"workout": [deepcopy(self.public)]}
        return deepcopy(self.rich if self.web else self.public)


def test_edit_preserves_rich_metadata_and_uses_v2():
    public, web = Session(), Session(web=True)
    client = HevyAppWorkouts(session=public, web_session=web)
    desired = Workout.model_validate(_workout_payload("w1"))
    desired.exercises[0].sets[0].weight_kg = 20
    client.update_workout("w1", desired)
    assert not any(c["method"] == "PUT" for c in public.calls)
    write = next(c for c in web.calls if c["method"] == "PUT")
    assert write["endpoint"] == "/v2/workout/w1"
    update = write["json"]["workoutUpdate"]
    assert update["is_private"] is True
    assert update["gym"]["gym_id"] == "gym"
    exercise = update["exercises"][0]
    assert exercise["title"] == "Historical title"
    assert exercise["rest_timer_seconds"] == 120
    assert exercise["volume_doubling_enabled"] is True
    assert exercise["sets"][0]["completed_at"] == "2026-01-01T00:30:00.117Z"
    assert exercise["sets"][0]["custom_metric"] == 0
    assert exercise["sets"][0]["weight_kg"] == 20


def test_success_response_cannot_hide_lost_timestamps():
    public, web = Session(), Session(web=True, drop_timestamp=True)
    client = HevyAppWorkouts(session=public, web_session=web)
    with pytest.raises(ValueError, match="verification"):
        client.update_workout("w1", Workout.model_validate(_workout_payload("w1")))


@pytest.mark.parametrize("change", ["stale", "id", "sets", "positions", "metadata"])
def test_unsafe_edits_fail_before_any_write(change):
    public, web = Session(), Session(web=True)
    desired = Workout.model_validate(_workout_payload("w1"))
    if change == "stale":
        desired.updated_at = "2025-12-01T00:00:00Z"
    elif change == "id":
        desired.id = "another"
    elif change == "sets":
        desired.exercises[0].sets.clear()
    elif change == "positions":
        desired.exercises[0].sets[0].index = 1
    else:
        del web.rich["is_private"]
    with pytest.raises(ValueError, match=r"changed|mismatch|cannot|positions|is_private"):
        HevyAppWorkouts(session=public, web_session=web).update_workout("w1", desired)
    assert not any(c["method"] == "PUT" for c in public.calls + web.calls)


def test_template_replacement_keeps_set_timing_and_historical_title():
    public, web = Session(), Session(web=True)
    desired = Workout.model_validate(_workout_payload("w1"))
    desired.exercises[0].exercise_template_id = "replacement"
    HevyAppWorkouts(session=public, web_session=web).update_workout("w1", desired)
    assert web.rich["exercises"][0]["exercise_template_id"] == "replacement"
    assert web.rich["exercises"][0]["title"] == "Historical title"
    assert web.rich["exercises"][0]["sets"][0]["completed_at"] == "2026-01-01T00:30:00.117Z"


def test_concurrent_edit_aborts_before_put():
    public = Session()

    class ChangingSession(Session):
        def make_request(self, **kwargs):
            result = super().make_request(**kwargs)
            self.rich["description"] = "Edited on phone"
            return result

    web = ChangingSession(web=True)
    with pytest.raises(ValueError, match="changed while preparing"):
        HevyAppWorkouts(session=public, web_session=web).update_workout(
            "w1",
            Workout.model_validate(_workout_payload("w1")),
        )
    assert not any(c["method"] == "PUT" for c in web.calls)


def test_null_completion_time_remains_null():
    public, web = Session(), Session(web=True)
    web.rich["exercises"][0]["sets"][0]["completed_at"] = None
    desired = Workout.model_validate(_workout_payload("w1"))
    desired.exercises[0].sets[0].reps = 8
    HevyAppWorkouts(session=public, web_session=web).update_workout("w1", desired)
    assert web.rich["exercises"][0]["sets"][0]["completed_at"] is None


def test_absent_optional_description_is_not_added_to_native_payload():
    public, web = Session(), Session(web=True)
    del web.rich["description"]
    desired = Workout.model_validate(_workout_payload("w1"))
    desired.exercises[0].sets[0].weight_kg = 20
    HevyAppWorkouts(session=public, web_session=web).update_workout("w1", desired)
    write = next(c for c in web.calls if c["method"] == "PUT")
    assert "description" not in write["json"]["workoutUpdate"]


def test_absent_volume_doubling_is_not_added_to_native_payload():
    public, web = Session(), Session(web=True)
    del web.rich["exercises"][0]["volume_doubling_enabled"]
    desired = Workout.model_validate(_workout_payload("w1"))
    desired.exercises[0].sets[0].weight_kg = 20
    HevyAppWorkouts(session=public, web_session=web).update_workout("w1", desired)
    write = next(c for c in web.calls if c["method"] == "PUT")
    assert "volume_doubling_enabled" not in write["json"]["workoutUpdate"]["exercises"][0]


def test_concept2_correction_updates_only_matched_set_and_verifies_native_ids():
    from datetime import UTC, datetime
    from fitness_tracker.apis.hevy_app.web.workouts import WebWorkouts
    from fitness_tracker.apis.hevy_app.workout_update import SetCorrection

    public, web = Session(), Session(web=True)
    web.rich["request_url"] = "https://api.hevyapp.com/workout/w1"
    client = HevyAppWorkouts(session=public, web_session=web)
    before = WebWorkouts(web).get("w1")
    corrected = client.correct_sets(
        "w1",
        before,
        [
            SetCorrection(
                exercise_index=0,
                set_index=0,
                source_set_id="set-old",
                distance_meters=400,
                duration_seconds=97.7,
                completed_at=datetime(2026, 1, 1, 0, 30, tzinfo=UTC),
                recording_key="123:0",
            )
        ],
    )
    row = corrected.exercises[0].sets[0]
    assert row.duration_seconds == 98
    assert row.distance_meters == 400
    assert row.completed_at == datetime(2026, 1, 1, 0, 30, tzinfo=UTC)
    assert row.id == "regenerated"
    assert web.rich["is_private"] is True
    assert row.weight_kg == 10
    assert "97.7" in corrected.exercises[0].notes
