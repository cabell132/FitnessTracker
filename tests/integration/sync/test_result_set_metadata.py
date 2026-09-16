"""Set metadata survives storage and result review artifact generation."""

import fitness_tracker.sync
from fitness_tracker.database import Store
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from tests.unit.sync.test_result_set_metadata import _workout, _rich


def test_fractional_rpe_survives_database_storage(store: Store) -> None:
    workout = _workout()
    workout.description = ""
    workout.workout_items[0].sets[0].rpe = 8.5
    with store.unit_of_work() as uow:
        uow.session.add(workout)
    with store.unit_of_work() as uow:
        saved = uow.hevy.get_workout(id="workout")
        assert saved.workout_items[0].sets[0].rpe == 8.5


def test_review_bundle_contains_rich_set_evidence(store: Store, tmp_path) -> None:
    import json

    from fitness_tracker.sync_review.hevy_to_true_coach_result import (
        HevyToTrueCoachResultReviewService,
    )

    workout = _workout()
    workout.description = ""
    with store.unit_of_work() as uow:
        uow.session.add(workout)

    def read_workout(workout_id: str) -> WebWorkout:
        assert workout_id == "workout"
        return _rich()

    service = HevyToTrueCoachResultReviewService(store, tmp_path, workout_reader=read_workout)
    bundle = service.write_review("workout")
    plan = json.loads(bundle.plan_path.read_text())
    assert "@12:40 · RPE 8.5" in plan["items"][0]["proposed_result_text"]
    assert plan["items"][0]["sets"][0]["source_set_id"] == "one"
