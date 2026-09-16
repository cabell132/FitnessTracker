"""Equipment associations preserve independently recorded Set weights."""

from decimal import Decimal

from fitness_tracker.database.models.tracker import Equipment, Exercise, Sets, Workout, WorkoutItem
from fitness_tracker.database.store import Store


def test_sled_assignment_preserves_recorded_load(store: Store) -> None:
    with store.unit_of_work() as uow:
        sled = Equipment(
            name="BLK BOX Dog Sled",
            loading_type="plate_loaded",
            base_weight_kg=Decimal(32),
            logged_weight_includes_base=False,
            details={"plate_sizes_kg": [1.25, 2.5, 5, 10, 15, 20, 25]},
        )
        item = WorkoutItem(
            workout=Workout(title="Sled session"),
            exercise=Exercise(name="Sled Push"),
            position=0,
            equipment=sled,
            sets=[Sets(index=0, type="normal", weight_kg=120, distance_meters=20)],
        )
        uow.session.add(item)
        uow.session.flush()
        item_id = item.id

    with store.unit_of_work() as uow:
        saved = uow.session.get(WorkoutItem, id=item_id)
        assert saved.equipment.base_weight_kg == Decimal(32)
        assert saved.equipment.logged_weight_includes_base is False
        assert saved.equipment.details["plate_sizes_kg"] == [1.25, 2.5, 5, 10, 15, 20, 25]
        assert saved.sets[0].weight_kg == 120
        assert saved.sets[0].distance_meters == 20


def test_workout_item_does_not_require_equipment(store: Store) -> None:
    with store.unit_of_work() as uow:
        item = WorkoutItem(
            workout=Workout(title="Existing session"),
            exercise=Exercise(name="Sled Pull"),
            position=0,
            sets=[Sets(index=0, type="normal", weight_kg=152)],
        )
        uow.session.add(item)
        uow.session.flush()
        item_id = item.id

    with store.unit_of_work() as uow:
        saved = uow.session.get(WorkoutItem, id=item_id)
        assert saved.equipment is None
        assert saved.sets[0].weight_kg == 152
