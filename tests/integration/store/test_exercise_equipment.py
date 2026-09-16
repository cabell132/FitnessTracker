"""Compatible choices do not select equipment for an exercise or performance."""

import pytest
from sqlalchemy.exc import IntegrityError

from fitness_tracker.database.models.tracker import Equipment, Exercise, Sets, Workout, WorkoutItem
from fitness_tracker.database.store import Store


def test_equipment_options_are_shared_without_changing_performed_usage(store: Store) -> None:
    with store.unit_of_work() as uow:
        trainer = Equipment(name="Functional Trainer", loading_type="selectorized")
        pulley = Equipment(name="Adjustable Pulley (MS24)", loading_type="selectorized")
        upright_row = Exercise(name="Upright Row", equipment_options=[trainer, pulley])
        face_pull = Exercise(name="Face Pull", equipment_options=[trainer])
        item = WorkoutItem(
            workout=Workout(title="Thursday"),
            exercise=upright_row,
            position=0,
            equipment=pulley,
            sets=[Sets(index=0, type="normal", weight_kg=33, reps=8)],
        )
        uow.session.add(item)
        uow.session.add(face_pull)
        uow.session.flush()
        item_id = item.id

    with store.unit_of_work() as uow:
        saved = uow.session.get(WorkoutItem, id=item_id)
        assert {e.name for e in saved.exercise.equipment_options} == {
            "Functional Trainer",
            "Adjustable Pulley (MS24)",
        }
        assert saved.exercise.default_equipment_id is None
        assert saved.equipment.name == "Adjustable Pulley (MS24)"
        assert saved.sets[0].weight_kg == 33
        assert (
            uow.session.get(Exercise, name="Face Pull").equipment_options[0].name
            == "Functional Trainer"
        )
        saved.exercise.equipment_options.clear()

    with store.unit_of_work() as uow:
        assert uow.session.get(WorkoutItem, id=item_id).equipment.name == "Adjustable Pulley (MS24)"


def test_duplicate_equipment_choice_is_rejected(store: Store) -> None:
    with store.unit_of_work() as uow:
        trainer = Equipment(name="Trainer", loading_type="selectorized")
        uow.session.add(Exercise(name="Upright Row", equipment_options=[trainer, trainer]))
        with pytest.raises(IntegrityError):
            uow.session.flush()
        uow.session.rollback()
