"""Smoke tests for Hevy domain helpers on Tx."""

from datetime import datetime

import pytest
from sqlalchemy import create_engine

from fitness_tracker.apis.hevy_app.types import (
    Exercise,
    ExerciseTemplate,
    Workout as HevyWorkoutPayload,
)
from fitness_tracker.config import Config
from fitness_tracker.apis.hevy_app.types.set import Set
from fitness_tracker.database.models.hevy_app import (
    HevyAppExercise,
    HevyAppWorkout,
    HevyAppWorkoutItem,
    HevyAppSets,
)
from fitness_tracker.database.store import Store


def test_reimport_refreshes_existing_workout_sets(store: Store) -> None:
    """Athlete edits and added sets survive repeat imports without duplicates."""
    with store.unit_of_work() as uow:
        uow.add(
            HevyAppExercise(
                id="reimport", name="Squat", type="weight", equipment="barbell", default=True
            )
        )
    workout = HevyWorkoutPayload(
        id="reimport",
        title="Squat",
        description="",
        start_time="2026-09-01T06:00:00Z",
        end_time="2026-09-01T07:00:00Z",
        created_at="2026-09-01T06:00:00Z",
        updated_at="2026-09-01T07:00:00Z",
        exercises=[
            Exercise(
                index=0,
                title="Squat",
                exercise_template_id="reimport",
                sets=[Set(index=0, type="normal", weight_kg=37, reps=10)],
            )
        ],
    )
    with store.unit_of_work() as uow:
        uow.hevy.add_workout(workout)
    workout.exercises[0].sets[0].weight_kg = 37.5
    workout.exercises[0].sets.append(Set(index=1, type="normal", weight_kg=40, reps=8))
    for _ in range(2):
        with store.unit_of_work() as uow:
            uow.hevy.add_workout(workout)
    item = store.query_one(HevyAppWorkoutItem, workout_id="reimport", index=0)
    assert item is not None
    sets = sorted(store.query_all(HevyAppSets, workout_item_id=item.id), key=lambda row: row.index)
    assert [(row.index, row.weight_kg, row.reps) for row in sets] == [(0, 37.5, 10), (1, 40, 8)]


def test_hevy_get_workout_returns_none(store: Store) -> None:
    """Verify returns None when no workout exists.

    Args:
        store (Store): In-memory store fixture.
    """
    with store.unit_of_work() as uow:
        assert uow.hevy.get_workout(id="missing") is None


def test_hevy_get_placeholders_empty(store: Store) -> None:
    """Verify returns empty list when no placeholders exist.

    Args:
        store (Store): In-memory store fixture.
    """
    with store.unit_of_work() as uow:
        assert uow.hevy.get_placeholders() == []


def test_hevy_add_and_delete_workout(store: Store) -> None:
    """Verify insert and delete of a bare workout row.

    Args:
        store (Store): In-memory store fixture.
    """
    dt = datetime(2025, 1, 1, 10, 0, 0)  # noqa: DTZ001
    with store.unit_of_work() as uow:
        uow.session.merge(
            HevyAppWorkout(
                id="w1",
                title="Push Day",
                description="",
                start_time=dt,
                end_time=datetime(2025, 1, 1, 11, 0, 0),  # noqa: DTZ001
                created_at=dt,
                updated_at=dt,
            )
        )

    with store.unit_of_work() as uow:
        assert uow.hevy.get_workout(id="w1") is not None
        uow.hevy.delete_workout(id="w1")

    with store.unit_of_work() as uow:
        assert uow.hevy.get_workout(id="w1") is None


def test_hevy_add_workout_item_normalizes_false_superset_id(store: Store) -> None:
    """Verify Hevy's false superset sentinel is stored as no superset."""
    dt = datetime(2026, 5, 18, 6, 0, 0)  # noqa: DTZ001
    with store.unit_of_work() as uow:
        uow.add(
            HevyAppExercise(
                id="template-1",
                name="Incline Treadmill Walk",
                type="duration",
                equipment="treadmill",
                default=True,
            )
        )
        uow.add(
            HevyAppWorkout(
                id="workout-1",
                title="Workout",
                description="",
                start_time=dt,
                end_time=dt,
                created_at=dt,
                updated_at=dt,
            )
        )
        uow.hevy_add_workout_item(
            workout_id="workout-1",
            exercise=Exercise(
                index=8,
                title="Incline Treadmill Walk",
                notes="",
                superset_id=False,  # type: ignore[arg-type]
                exercise_template_id="template-1",
                sets=[],
            ),
        )

    item = store.query_one(HevyAppWorkoutItem, workout_id="workout-1", index=8)
    assert item is not None
    assert item.superset_id is None


def test_hevy_add_workout_item_preserves_zero_superset_id(store: Store) -> None:
    """Verify valid zero-based superset groups are not treated as false sentinels."""
    dt = datetime(2026, 5, 18, 6, 0, 0)  # noqa: DTZ001
    with store.unit_of_work() as uow:
        uow.add(
            HevyAppExercise(
                id="template-1",
                name="Incline Treadmill Walk",
                type="duration",
                equipment="treadmill",
                default=True,
            )
        )
        uow.add(
            HevyAppWorkout(
                id="workout-1",
                title="Workout",
                description="",
                start_time=dt,
                end_time=dt,
                created_at=dt,
                updated_at=dt,
            )
        )
        uow.hevy_add_workout_item(
            workout_id="workout-1",
            exercise=Exercise(
                index=8,
                title="Incline Treadmill Walk",
                notes="",
                superset_id=0,
                exercise_template_id="template-1",
                sets=[],
            ),
        )

    item = store.query_one(HevyAppWorkoutItem, workout_id="workout-1", index=8)
    assert item is not None
    assert item.superset_id == 0


def test_hevy_add_workout_normalizes_optional_text_fields(store: Store) -> None:
    """Verify nullable API text fields fit non-null local columns."""
    with store.unit_of_work() as uow:
        uow.add(
            HevyAppExercise(
                id="template-2",
                name="Bench Press",
                type="weight",
                equipment="barbell",
                default=True,
            )
        )
        uow.hevy_add_workout(
            HevyWorkoutPayload(
                id="workout-2",
                title="Bench Day",
                description=None,
                start_time="2026-05-18T06:00:00Z",
                end_time="2026-05-18T07:00:00Z",
                created_at="2026-05-18T06:00:00Z",
                updated_at="2026-05-18T07:00:00Z",
                exercises=[
                    Exercise(
                        index=0,
                        title="Bench Press",
                        notes=None,
                        exercise_template_id="template-2",
                        sets=[],
                    )
                ],
            )
        )

    workout = store.query_one(HevyAppWorkout, id="workout-2")
    item = store.query_one(HevyAppWorkoutItem, workout_id="workout-2", index=0)
    assert workout is not None
    assert workout.description == ""
    assert item is not None
    assert item.notes == ""


def test_hevy_add_workout_item_fetches_missing_template_from_injected_source(
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing Hevy templates are fetched from the caller-provided API source."""
    monkeypatch.setattr(
        Config,
        "from_env",
        pytest.fail,
    )

    exercise = Exercise(
        index=0,
        title="Goblet Squat",
        notes="",
        exercise_template_id="template-1",
        sets=[],
    )
    template = ExerciseTemplate(
        id="template-1",
        title="Goblet Squat",
        type="weight_reps",
        primary_muscle_group="quadriceps",
        secondary_muscle_groups=["glutes"],
        equipment="dumbbell",
        is_custom=False,
    )
    requested: list[str] = []

    class FakeExercises:
        def get_template(self, template_id: str) -> ExerciseTemplate | None:
            requested.append(template_id)
            return template

    class FakeHevyClient:
        exercises = FakeExercises()

    engine = create_engine("sqlite:///:memory:")
    store_with_fetcher = Store(engine, hevy_client=FakeHevyClient())
    store_with_fetcher.init_db()

    with store_with_fetcher.unit_of_work() as uow:
        uow.session.merge(
            HevyAppWorkout(
                id="w1",
                title="Leg Day",
                description="",
                start_time=datetime(2025, 1, 1, 10, 0, 0),  # noqa: DTZ001
                end_time=datetime(2025, 1, 1, 11, 0, 0),  # noqa: DTZ001
                created_at=datetime(2025, 1, 1, 10, 0, 0),  # noqa: DTZ001
                updated_at=datetime(2025, 1, 1, 10, 0, 0),  # noqa: DTZ001
            )
        )
        uow.hevy.add_workout_item(
            workout_id="w1",
            exercise=exercise,
        )

    assert requested == ["template-1"]
    persisted = store_with_fetcher.query_one(HevyAppExercise, id="template-1")
    assert persisted is not None
    assert persisted.name == "Goblet Squat"
