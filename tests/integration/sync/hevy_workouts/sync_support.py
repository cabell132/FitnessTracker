"""Performed-source and prescription fakes for full Workout sync scenarios."""

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock
import json
import pytest

from fitness_tracker.apis.hevy_app.types import Workout as HevyWorkout
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.apis.true_coach.types import Workout as TCWorkout, WorkoutItem, WorkoutResponse
from fitness_tracker.database.models.hevy_app import HevyAppExercise
from fitness_tracker.database.models.tracker import Workout, Sets
from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync.hevy_workouts.workflow import HevyWorkoutSync
from tests.unit.apis.hevy_app.test_workouts import _workout_payload
from tests.unit.apis.hevy_app.test_workout_metadata import rich_workout


def setup_sync(store, tmp_path, *, cardio=False):
    public, rich = _performed_evidence(cardio)
    with store.unit_of_work() as tx:
        tx.concept2.session.add(
            HevyAppExercise(
                id="template",
                name=public["exercises"][0]["title"],
                type="distance_duration" if cardio else "weight_reps",
                equipment="machine",
            )
        )
    response, tc_workout, tc_item = _prescription(public)
    hevy, tc = MagicMock(), MagicMock()
    hevy.workouts.get_workout.return_value = HevyWorkout.model_validate(public)
    tc.workouts.inspect.return_value = response
    tc.workouts.inspect_workout_item.side_effect = lambda item_id: next(
        item for item in response.workout_items if item.id == item_id
    )

    def update(_id, body):
        tc_item.result = body.result
        tc_item.state = body.state

    tc.workouts.update_workout_item.side_effect = update
    tc.workouts.mark_as_completed.side_effect = lambda _id: setattr(
        tc_workout, "state", "completed"
    )
    deps = SyncDeps(
        store,
        hevy,
        tc,
        MagicMock(),
        MagicMock(),
        MagicMock(),
        result_workout_reader=lambda _: WebWorkout.model_validate(rich),
    )
    deps.dbx.files_download.return_value = (None, MagicMock(content=b""))
    return HevyWorkoutSync(deps, tmp_path), tc, tc_workout


def _performed_evidence(cardio):
    public = _workout_payload("w1")
    public["title"] = "01 Jan 2026\nSession\n123"
    rich = rich_workout()
    rich["name"] = public["title"]
    public["exercises"][0]["title"] = "Rowing Machine" if cardio else "Exercise"
    rich["exercises"][0]["title"] = public["exercises"][0]["title"]
    if cardio:
        for row in [public["exercises"][0]["sets"][0], rich["exercises"][0]["sets"][0]]:
            row.update(reps=None, weight_kg=None, distance_meters=1000, duration_seconds=240)
    return public, rich


def _prescription(public):
    from tests.integration.sync.test_hevy_to_true_coach_result_review import (
        _true_coach_workout_payload,
    )

    tc_workout = _true_coach_workout_payload(123, [4])
    tc_item = WorkoutItem(
        id=4,
        workout_id=123,
        name=public["exercises"][0]["title"],
        info="1 x 10",
        result="",
        is_circuit=False,
        state="pending",
        linked=False,
        position=1,
        assessment_id=None,
        created_at="2026-01-01",
        exercise_id=None,
        request_video=False,
    )
    response = WorkoutResponse.model_construct(workouts=[tc_workout], workout_items=[tc_item])
    return response, tc_workout, tc_item


def _recording_with_strokes():
    from fitness_tracker.apis.concept2 import ResultDocument

    return ResultDocument.parse(
        {
            "id": 1,
            "user_id": 2,
            "type": "rower",
            "workout_type": "FixedDistanceSplits",
            "date": "2026-01-01 00:30:00",
            "date_utc": "2026-01-01 00:30:00",
            "distance": 1001,
            "time": 2405,
        },
        {"data": [{"t": 10, "p": 0}, {"t": 20, "p": 1250}, {"t": 40, "p": 1200}]},
    )


def _native_corrections(sync):
    from fitness_tracker.apis.hevy_app.workouts import HevyAppWorkouts
    from tests.unit.apis.hevy_app.test_workout_metadata import Session

    web = Session(web=True)
    web.rich = sync.deps.result_workout_reader("w1").model_dump(mode="json") | {
        key: value for key, value in rich_workout().items() if key not in {"exercises", "name"}
    }
    web.rich["exercises"][0]["volume_doubling_enabled"] = False
    original = sync.deps.hevy.workouts.get_workout.return_value

    def public_read(_):
        data = original.model_dump()
        for public, rich in zip(data["exercises"], web.rich["exercises"], strict=True):
            public["notes"] = rich["notes"]
            public["sets"] = [{**row, "type": row["indicator"]} for row in rich["sets"]]
        return HevyWorkout.model_validate(data)

    sync.deps.result_workout_reader = lambda _: WebWorkout.model_validate(web.rich)
    sync.review._workout_reader = sync.deps.result_workout_reader
    sync.deps.hevy.workouts.get_workout.side_effect = public_read
    sync.deps.hevy.workouts.correct_sets.side_effect = HevyAppWorkouts(
        MagicMock(), web
    ).correct_sets
    return web
