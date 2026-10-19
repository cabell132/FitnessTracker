"""Persist complete performed work and rich Set identities without a True Coach cascade."""

from datetime import UTC, datetime
from fitness_tracker.apis.hevy_app.types import (
    Workout as HevyWorkout,
    Exercise as HevyExercise,
    Set as HevySet,
)
from fitness_tracker.apis.hevy_app.web.models import WebWorkout, WebExercise, WebSet
from fitness_tracker.database import Store
from fitness_tracker.database.models.hevy_app import HevyAppWorkoutItem, HevyAppSets, HevyAppWorkout
from fitness_tracker.database.models.tracker import Workout, WorkoutItem, Exercise, Sets
from fitness_tracker.database.models.concept2 import Concept2ResultSet
from fitness_tracker.database.tx import Tx

_FIELDS = ("type", "weight_kg", "reps", "distance_meters", "duration_seconds", "rpe")


def persist_workout(tx: Tx, source: HevyWorkout, rich: WebWorkout) -> None:
    """Import all performed Sets, retaining canonical IDs and authoritative values.

    Args:
        tx (Tx): Current atomic database transaction.
        source (HevyWorkout): Fresh public Hevy Workout.
        rich (WebWorkout): Matching rich website evidence.

    Raises:
        ValueError: If evidence is missing, inconsistent, or requires review.
    """
    if source.id != rich.id or len(source.exercises) != len(rich.exercises):
        msg = "Public and rich Hevy Workouts differ"
        raise ValueError(msg)
    _remove_missing(tx, source)
    tx.hevy.add_workout(source)
    tx.orm.flush()
    workout = tx.orm.query(Workout).filter_by(hevy_app_id=source.id).one_or_none()
    if workout is None:
        workout = Workout(hevy_app_id=source.id)
        tx.orm.add(workout)
    workout.title, workout.description = source.title, source.description
    workout.start_date = datetime.fromisoformat(source.start_time)
    workout.end_date = datetime.fromisoformat(source.end_time)
    tx.orm.flush()
    for public, web in zip(source.exercises, rich.exercises, strict=True):
        _persist_item(tx, workout, (public, web))
    tx.orm.flush()


def verify_workout(store: Store, source: HevyWorkout, rich: WebWorkout) -> dict[str, int]:
    """Read back source and canonical rows, allowing only recorded Concept2 differences.

    Args:
        store (Store): Configured main database.
        source (HevyWorkout): Fresh public Hevy Workout.
        rich (WebWorkout): Matching rich website evidence.

    Returns:
        dict[str, int]: Result of the operation.
    """
    with store.unit_of_work() as tx:
        return verify_snapshot(tx, source, rich)


def verify_snapshot(tx: Tx, source: HevyWorkout, rich: WebWorkout) -> dict[str, int]:
    """Verify in the import transaction before its checkpoint may advance.

    Args:
        tx (Tx): Current atomic database transaction.
        source (HevyWorkout): Fresh public Hevy Workout.
        rich (WebWorkout): Matching rich website evidence.

    Returns:
        dict[str, int]: Result of the operation.

    Raises:
        ValueError: If evidence is missing, inconsistent, or requires review.
    """
    tx.orm.flush()
    tx.orm.expire_all()
    count = 0
    if tx.orm.query(HevyAppWorkoutItem).filter_by(workout_id=source.id).count() != len(
        source.exercises
    ):
        msg = "Stored exercise count differs from Hevy; reconcile removed exercises"
        raise ValueError(msg)
    for exercise, web in zip(source.exercises, rich.exercises, strict=True):
        item = (
            tx.orm.query(HevyAppWorkoutItem)
            .filter_by(workout_id=source.id, index=exercise.index)
            .one()
        )
        canonical = tx.orm.query(WorkoutItem).filter_by(hevy_app_id=item.id).one()
        if canonical.exercise.hevy_app_id != exercise.exercise_template_id:
            msg = "Stored canonical exercise identity differs"
            raise ValueError(msg)
        if len(item.sets) != len(exercise.sets) or len(canonical.sets) != len(exercise.sets):
            msg = "Stored Set count differs from Hevy"
            raise ValueError(msg)
        for logged, metadata in zip(exercise.sets, web.sets, strict=True):
            row = next(s for s in item.sets if s.index == logged.index)
            target = next(s for s in canonical.sets if s.index == logged.index)
            _verify_set(tx, (row, target), (logged, metadata))
            count += 1
    return {"exercises": len(source.exercises), "sets": count}


def _persist_item(tx: Tx, workout: Workout, evidence: tuple[HevyExercise, WebExercise]) -> None:
    public, web = evidence
    if public.exercise_template_id != web.exercise_template_id or len(public.sets) != len(web.sets):
        msg = "Public and rich Hevy exercises differ"
        raise ValueError(msg)
    local = (
        tx.orm.query(HevyAppWorkoutItem)
        .filter_by(workout_id=workout.hevy_app_id, index=public.index)
        .one()
    )
    item = tx.orm.query(WorkoutItem).filter_by(hevy_app_id=local.id).one_or_none()
    exercise = _exercise(tx, public)
    if item is not None and item.exercise_id != exercise.id:
        for target in list(item.sets):
            _delete_set(tx, target)
        item.exercise_id = exercise.id
        item.true_coach_id = None
        item.equipment_id = None
        tx.orm.flush()
    if item is None:
        item = WorkoutItem(
            workout_id=workout.id,
            exercise_id=exercise.id,
            hevy_app_id=local.id,
            position=public.index,
            rest=web.rest_seconds or 0,
        )
        tx.orm.add(item)
        tx.orm.flush()
    item.position, item.rest = public.index, web.rest_seconds or 0
    for logged, metadata in zip(public.sets, web.sets, strict=True):
        _persist_set(tx, item, (logged, metadata))


def _persist_set(tx: Tx, item: WorkoutItem, evidence: tuple[HevySet, WebSet]) -> None:
    logged, metadata = evidence
    if logged.index != metadata.index or logged.type != metadata.indicator:
        msg = "Public and rich Hevy Set identities differ"
        raise ValueError(msg)
    for field in _FIELDS[1:]:
        if getattr(logged, field) != getattr(metadata, field):
            msg = f"Public and rich Hevy {field} differs"
            raise ValueError(msg)
    row = (
        tx.orm.query(HevyAppSets)
        .filter_by(workout_item_id=item.hevy_app_id, index=logged.index)
        .one()
    )
    target = tx.orm.query(Sets).filter_by(workout_item_id=item.id, index=logged.index).one_or_none()
    if target is None:
        target = Sets(
            workout_item_id=item.id,
            index=logged.index,
            hevy_app_id=row.id,
            type=logged.type,
        )
        tx.orm.add(target)
        tx.orm.flush()
    authoritative = (
        tx.orm.query(Concept2ResultSet)
        .filter_by(tracker_set_id=target.id, measurements_authoritative=True)
        .one_or_none()
    )
    _verify_identity((row, target), metadata, authoritative)
    row.source_set_id, row.completed_at = metadata.id, metadata.completed_at
    for field in _FIELDS:
        if authoritative and field in {"distance_meters", "duration_seconds"}:
            continue
        setattr(target, field, getattr(logged, field))
    _retain_completion(target, authoritative, evidence)


def _retain_completion(
    target: Sets, authority: Concept2ResultSet | None, evidence: tuple[HevySet, WebSet]
) -> None:
    logged, metadata = evidence
    if authority:
        if logged.distance_meters not in {
            authority.distance_meters,
            authority.original_hevy_distance_meters,
        }:
            msg = "Hevy changed a Concept2-linked distance; review required"
            raise ValueError(msg)
    else:
        target.completed_at, target.completion_source = metadata.completed_at, "hevy"


def _verify_set(tx: Tx, rows: tuple[HevyAppSets, Sets], evidence: tuple[HevySet, WebSet]) -> None:
    row, target = rows
    logged, metadata = evidence
    authority = (
        tx.orm.query(Concept2ResultSet)
        .filter_by(tracker_set_id=target.id, measurements_authoritative=True)
        .one_or_none()
    )
    for field in _FIELDS:
        expected = getattr(logged, field)
        if getattr(row, field) != expected:
            msg = f"Stored Hevy {field} differs"
            raise ValueError(msg)
        if authority and field == "distance_meters":
            expected = authority.distance_meters
        if authority and field == "duration_seconds":
            expected = authority.effective_duration_tenths / 10
        if getattr(target, field) != expected:
            msg = f"Stored canonical {field} differs"
            raise ValueError(msg)
    if _utc(row.completed_at) != metadata.completed_at or (
        not authority and _utc(target.completed_at) != metadata.completed_at
    ):
        msg = "Stored completion timestamp differs"
        raise ValueError(msg)
    if row.source_set_id != metadata.id:
        msg = "Stored native identity differs"
        raise ValueError(msg)


def _delete_set(tx: Tx, target: Sets) -> None:
    for authority in tx.orm.query(Concept2ResultSet).filter_by(tracker_set_id=target.id):
        authority.tracker_set_id = None
        authority.measurements_authoritative = False
    tx.orm.flush()
    tx.orm.delete(target)
    tx.orm.flush()


def _remove_missing(tx: Tx, source: HevyWorkout) -> None:
    """Mirror removed source rows while retaining prescriptions and Concept2 evidence.

    Args:
        tx (Tx): Current atomic database transaction.
        source (HevyWorkout): Fresh public Hevy Workout.
    """
    expected = {e.index: {s.index for s in e.sets} for e in source.exercises}
    _remove_items(tx, source.id, expected)


def _remove_items(tx: Tx, workout_id: str, expected: dict[int, set[int]]) -> None:
    for local in tx.orm.query(HevyAppWorkoutItem).filter_by(workout_id=workout_id).all():
        item = tx.orm.query(WorkoutItem).filter_by(hevy_app_id=local.id).one_or_none()
        removed = local.index not in expected
        for row in list(local.sets):
            if removed or row.index not in expected[local.index]:
                if item:
                    for target in list(item.sets):
                        if target.index == row.index:
                            _delete_set(tx, target)
                tx.orm.delete(row)
        if removed:
            if item:
                item.hevy_app_id = None
                tx.orm.flush()
                if item.true_coach_id is None:
                    tx.orm.delete(item)
            tx.orm.flush()
            tx.orm.delete(local)
    tx.orm.flush()


def _utc(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def _verify_identity(
    rows: tuple[HevyAppSets, Sets], metadata: WebSet, authority: Concept2ResultSet | None
) -> None:
    row, target = rows
    if authority is None or row.source_set_id in (None, metadata.id):
        return
    same_correction = (
        _utc(target.completed_at) == metadata.completed_at
        and target.distance_meters == metadata.distance_meters
        and int(target.duration_seconds + 0.5) == metadata.duration_seconds
    )
    if not same_correction:
        msg = "Native Set identity changed for Concept2-linked work; correspondence needs review"
        raise ValueError(msg)


def _exercise(tx: Tx, public: HevyExercise) -> Exercise:
    exercise = tx.orm.query(Exercise).filter_by(hevy_app_id=public.exercise_template_id).first()
    if exercise is not None:
        return exercise
    named = tx.orm.query(Exercise).filter_by(name=public.title).one_or_none()
    if named is not None and named.hevy_app_id is None:
        named.hevy_app_id = public.exercise_template_id
        return named
    name = f"{public.title} (Hevy {public.exercise_template_id})" if named else public.title
    exercise = Exercise(name=name, hevy_app_id=public.exercise_template_id)
    tx.orm.add(exercise)
    tx.orm.flush()
    return exercise


def delete_source_workout(tx: Tx, workout_id: str) -> None:
    """Mirror a confirmed source deletion without deleting True Coach records.

    Args:
        tx (Tx): Current atomic database transaction.
        workout_id (str): Hevy API Workout UUID.
    """
    _remove_items(tx, workout_id, {})
    workout = tx.orm.query(Workout).filter_by(hevy_app_id=workout_id).one_or_none()
    if workout:
        workout.hevy_app_id = None
        tx.orm.flush()
        if workout.true_coach_id is None:
            tx.orm.delete(workout)
            tx.orm.flush()
    source = tx.orm.get(HevyAppWorkout, workout_id)
    if source:
        tx.orm.delete(source)
