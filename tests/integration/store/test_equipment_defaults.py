"""Exercise defaults apply only when the import creates a Workout Item."""

import pytest

from fitness_tracker.database.models.tracker import Equipment, Exercise, Workout, WorkoutItem
from fitness_tracker.database.models.true_coach import (
    TrueCoachExercise,
    TrueCoachWorkout,
    TrueCoachWorkoutItem,
)
from fitness_tracker.database.store import Store


@pytest.fixture
def defaults_store(store: Store) -> Store:
    with store.unit_of_work() as uow:
        uow.session.add(Equipment(id=1, name="Dumbbells", loading_type="fixed_weight"))
        uow.session.add(Equipment(id=2, name="Other equipment", loading_type="fixed_weight"))
        uow.session.add(TrueCoachWorkout(id=10, title="Workout"))
        uow.session.add(TrueCoachExercise(id=20, name="Dumbbell Press"))
        uow.session.flush()
        uow.session.add(Workout(id=30, true_coach_id=10))
        uow.session.add(
            Exercise(id=40, name="Dumbbell Press", true_coach_id=20, default_equipment_id=1)
        )
        uow.session.add(
            TrueCoachWorkoutItem(
                id=50, workout_id=10, exercise_id=20, name="Press", state="open", position=0
            )
        )
        uow.session.flush()
        # A source-less row must not stop new imports through SQL NULL semantics.
        uow.session.add(WorkoutItem(id=60, workout_id=30, exercise_id=40, position=9))
    return store


@pytest.mark.parametrize("case", [(1, False, 1), (None, False, None), (1, True, None)])
def test_new_item_uses_default_except_for_circuits(
    defaults_store: Store, case: tuple[int | None, bool, int | None]
) -> None:
    default_id, is_circuit, expected = case
    with defaults_store.unit_of_work() as uow:
        uow.session.get(Exercise, id=40).default_equipment_id = default_id
        uow.session.get(TrueCoachWorkoutItem, id=50).is_circuit = is_circuit
        uow.session.flush()
        uow.cross_domain.insert_tc_tracker_workout_items()
    saved = defaults_store.query_one(WorkoutItem, true_coach_id=50)
    assert saved is not None
    assert saved.equipment_id == expected
    assert defaults_store.query_one(WorkoutItem, id=60).equipment_id is None


def test_changed_default_preserves_existing_assignment_and_override(defaults_store: Store) -> None:
    with defaults_store.unit_of_work() as uow:
        uow.cross_domain.insert_tc_tracker_workout_items()
        uow.session.add(
            TrueCoachWorkoutItem(
                id=51, workout_id=10, exercise_id=20, name="Press", state="open", position=1
            )
        )
        uow.session.flush()
        uow.cross_domain.insert_tc_tracker_workout_items()
        uow.session.get(WorkoutItem, true_coach_id=51).equipment_id = 2
        uow.session.get(Exercise, id=40).default_equipment_id = None
        uow.session.add(
            TrueCoachWorkoutItem(
                id=52, workout_id=10, exercise_id=20, name="Press", state="open", position=2
            )
        )
        uow.session.flush()
        uow.cross_domain.insert_tc_tracker_workout_items()
    assert defaults_store.query_one(WorkoutItem, true_coach_id=50).equipment_id == 1
    assert defaults_store.query_one(WorkoutItem, true_coach_id=51).equipment_id == 2
    assert defaults_store.query_one(WorkoutItem, true_coach_id=52).equipment_id is None
