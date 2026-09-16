"""Result formatting preserves effort identity and recorded precision."""

from datetime import UTC, datetime
import pytest
import fitness_tracker.sync
from fitness_tracker.apis.hevy_app.types import Set
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.database.models.hevy_app import (
    HevyAppExercise,
    HevyAppSets,
    HevyAppWorkout,
    HevyAppWorkoutItem,
)
from fitness_tracker.sync_review.hevy_to_true_coach_result_planner import (
    HevyToTrueCoachResultSyncPlanner,
)


def _workout() -> HevyAppWorkout:
    return HevyAppWorkout(
        id="workout",
        title="Push",
        start_time=datetime.fromtimestamp(0, UTC),
        end_time=datetime.fromtimestamp(5000, UTC),
        workout_items=[
            HevyAppWorkoutItem(
                id=1,
                index=0,
                name="Bench",
                notes="",
                exercise_id="bench",
                exercise=HevyAppExercise(
                    id="bench", name="Bench", type="weight_reps", equipment="barbell"
                ),
                sets=[
                    HevyAppSets(index=0, type="normal", reps=8, weight_kg=80),
                    HevyAppSets(index=1, type="dropset", reps=6, weight_kg=60),
                ],
            )
        ],
    )


def _rich() -> WebWorkout:
    return WebWorkout.model_validate(
        {
            "id": "workout",
            "name": "Push",
            "start_time": 0,
            "end_time": 5000,
            "exercises": [
                {
                    "id": "block",
                    "exercise_template_id": "bench",
                    "title": "Bench",
                    "sets": [
                        {
                            "id": "one",
                            "index": 0,
                            "indicator": "normal",
                            "reps": 8,
                            "weight_kg": 80,
                            "completed_at": "1970-01-01T00:12:40.999Z",
                            "rpe": 8.5,
                        },
                        {
                            "id": "two",
                            "index": 1,
                            "indicator": "dropset",
                            "reps": 6,
                            "weight_kg": 60,
                            "completed_at": "1970-01-01T00:13:00Z",
                            "rpe": 9,
                        },
                    ],
                }
            ],
        }
    )


def test_completion_and_fractional_rpe_stay_beside_each_drop_effort() -> None:
    plan = HevyToTrueCoachResultSyncPlanner().plan(_workout(), rich_workout=_rich())
    assert plan["items"][0]["proposed_result_text"] == (
        "8 x 80 kg — @12:40 · RPE 8.5 > 6 x 60 kg — @13:00 · RPE 9\n\n"
        "@ = time into workout when marked complete"
    )
    assert plan["items"][0]["sets"][0]["source_set_id"] == "one"
    assert plan["items"][0]["sets"][0]["completed_at"] == "1970-01-01T00:12:40.999000+00:00"


def test_missing_metadata_keeps_existing_results() -> None:
    rich = _rich()
    for set_ in rich.exercises[0].sets:
        set_.completed_at = None
        set_.rpe = None
    plan = HevyToTrueCoachResultSyncPlanner().plan(_workout(), rich_workout=rich)
    assert plan["items"][0]["proposed_result_text"] == "8 x 80 kg > 6 x 60 kg"


def test_changed_snapshot_blocks_automatic_metadata_join() -> None:
    rich = _rich()
    rich.exercises[0].sets[0].reps = 7
    plan = HevyToTrueCoachResultSyncPlanner().plan(_workout(), rich_workout=rich)
    assert "snapshot differs" in plan["warnings"][0]
    assert "@" not in plan["items"][0]["proposed_result_text"]


@pytest.mark.parametrize(("seconds", "expected"), [(0, "@0:00"), (3661, "@61:01"), (5001, None)])
def test_elapsed_timing_bounds(seconds: int, expected: str | None) -> None:
    rich = _rich()
    rich.exercises[0].sets[0].completed_at = datetime.fromtimestamp(seconds, UTC)
    plan = HevyToTrueCoachResultSyncPlanner().plan(_workout(), rich_workout=rich)
    first_effort = plan["items"][0]["proposed_result_text"].split(" > ")[0]
    if expected:
        assert expected in first_effort
    else:
        assert "@" not in first_effort
        assert "outside the Workout" in plan["warnings"][0]


def test_public_hevy_set_accepts_fractional_rpe() -> None:
    assert Set(index=0, type="normal", rpe=8.5).rpe == 8.5
