"""Exercise migration uses the real v2 update adapter without metadata loss."""

import pytest

from fitness_tracker.apis.hevy_app.workouts import HevyAppWorkouts
from fitness_tracker.database.models.hevy_app import HevyAppWorkoutItem
from fitness_tracker.maintenance.hevy_exercise_migration import HevyExerciseTemplateMigrationService
from tests.unit.apis.hevy_app.test_workout_metadata import Session
from tests.integration.maintenance.test_hevy_exercise_migration import _seed


@pytest.mark.parametrize("drop_timestamp", [False, True])
def test_migration_requires_verified_native_update_before_local_changes(store, drop_timestamp):
    _seed(store, include_target_in_same_workout=False)
    public, web = Session(), Session(web=True, drop_timestamp=drop_timestamp)
    public.public["exercises"][0]["exercise_template_id"] = "source"
    web.rich["exercises"][0]["exercise_template_id"] = "source"
    service = HevyExerciseTemplateMigrationService(
        store, HevyAppWorkouts(session=public, web_session=web)
    )
    wid = service.plan("source", "target").workout_ids[0]
    public.public["id"] = wid
    web.rich["id"] = wid
    if drop_timestamp:
        with pytest.raises(ValueError, match="verification"):
            service.apply("source", "target", limit=1)
    else:
        result = service.apply("source", "target", limit=1)
        assert result.api_updates[0].replaced_exercises == 1
        assert web.rich["exercises"][0]["sets"][0]["completed_at"] == "2026-01-01T00:30:00.117Z"
        assert web.rich["is_private"] is True
        assert web.rich["exercises"][0]["rest_seconds"] == 120
    with store.unit_of_work() as uow:
        item = uow.session.query(HevyAppWorkoutItem).filter_by(workout_id=wid).one()
        assert item.exercise_id == ("source" if drop_timestamp else "target")
