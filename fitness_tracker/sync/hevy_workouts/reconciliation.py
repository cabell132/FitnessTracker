"""Apply reviewed Concept2 correspondences while preserving original Hevy evidence."""

from datetime import UTC, datetime, timedelta
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.apis.hevy_app.workout_update import SetCorrection
from fitness_tracker.database import Store
from fitness_tracker.database.tx import Tx
from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.database.models.hevy_app import HevyAppWorkoutItem
from fitness_tracker.database.models.tracker import WorkoutItem, Sets
from fitness_tracker.sync.concept2_tracker.matching import SetMatch, Recording


def reconcile(
    store: Store, rich: WebWorkout, mapping: tuple[list[SetMatch], dict[str, str]]
) -> list[SetCorrection]:
    """Validate the entire mapping before atomically replacing measurements and timing.

    Args:
        store (Store): Configured main database.
        rich (WebWorkout): Matching rich website evidence.
        mapping (tuple[list[SetMatch], dict[str, str]]): Candidate matches and
            reviewed source selections.

    Returns:
        list[SetCorrection]: Result of the operation.

    Raises:
        ValueError: If evidence is missing, inconsistent, or requires review.
    """
    matches, choices = mapping
    unknown = set(choices) - {f"{m.exercise_index}:{m.set_index}" for m in matches}
    if unknown:
        msg = f"Unknown Concept2 decision positions: {sorted(unknown)}"
        raise ValueError(msg)
    corrections = []
    with store.unit_of_work() as tx:
        used = set()
        for match in matches:
            candidate = _candidate(match, choices)
            if candidate is None:
                continue
            choice = candidate.key
            if choice in used:
                msg = "Concept2 recording cannot map to multiple Sets"
                raise ValueError(msg)
            used.add(choice)
            corrections.append(_replace(tx, rich, (match, candidate)))
    return corrections


def _candidate(match: SetMatch, choices: dict[str, str]) -> Recording | None:
    choice = choices.get(f"{match.exercise_index}:{match.set_index}", match.selected)
    if choice == "no_match" or (choice is None and not match.candidates):
        return None
    if choice is None:
        msg = f"Concept2 mapping needs review: {match.exercise_index}:{match.set_index}"
        raise ValueError(msg)
    candidate = next((c for c in match.candidates if c.key == choice), None)
    if candidate is None or candidate.completed_at is None:
        msg = "Selected Concept2 recording lacks verified completion timing"
        raise ValueError(msg)
    return candidate


def _validate_mapping(result: Concept2Result, source: Concept2ResultSet, target: Sets) -> None:
    item = target.workout_item
    if source.tracker_set_id not in (None, target.id):
        msg = "Concept2 recording is already linked to another Set"
        raise ValueError(msg)
    if result.exercise_id not in (None, item.exercise_id):
        msg = "Concept2 exercise identity conflicts with reviewed target"
        raise ValueError(msg)
    if result.equipment_id is not None and item.equipment_id not in (
        None,
        result.equipment_id,
    ):
        msg = "Concept2 equipment conflicts with reviewed target"
        raise ValueError(msg)
    result.exercise_id = item.exercise_id
    if result.equipment_id is None:
        result.equipment_id = item.equipment_id
    else:
        item.equipment_id = result.equipment_id


def _replace(tx: Tx, rich: WebWorkout, selection: tuple[SetMatch, Recording]) -> SetCorrection:
    match, candidate = selection
    completed_at, completion_source = _completion(rich, match, candidate)
    local = (
        tx.orm.query(HevyAppWorkoutItem)
        .filter_by(workout_id=rich.id, index=match.exercise_index)
        .one()
    )
    item = tx.orm.query(WorkoutItem).filter_by(hevy_app_id=local.id).one()
    target = tx.orm.query(Sets).filter_by(workout_item_id=item.id, index=match.set_index).one()
    result = tx.orm.query(Concept2Result).filter_by(source_result_id=candidate.result_id).one()
    source = (
        tx.orm.query(Concept2ResultSet)
        .filter_by(result_id=result.id, position=candidate.position)
        .one()
    )
    _validate_mapping(result, source, target)
    if source.original_hevy_distance_meters is None:
        source.original_hevy_distance_meters = target.distance_meters
    source.tracker_set_id, source.measurements_authoritative = target.id, True
    target.distance_meters, target.duration_seconds = (
        candidate.distance_meters,
        candidate.duration_seconds,
    )
    target.completed_at, target.completion_source = (
        completed_at.astimezone(UTC),
        completion_source,
    )
    return SetCorrection(
        exercise_index=match.exercise_index,
        set_index=match.set_index,
        source_set_id=match.source_set_id,
        distance_meters=candidate.distance_meters,
        duration_seconds=candidate.duration_seconds,
        completed_at=completed_at,
        recording_key=candidate.key,
    )


def _completion(rich: WebWorkout, match: SetMatch, candidate: Recording) -> tuple[datetime, str]:
    concept2_finish = candidate.completed_at
    if concept2_finish is None:
        msg = "Selected Concept2 recording lacks verified completion timing"
        raise ValueError(msg)
    hevy = next(
        row for row in rich.exercises[match.exercise_index].sets if row.index == match.set_index
    )
    # Concept2 can report only whole minutes; never move an earlier Hevy finish later.
    completed_at, completion_source = concept2_finish, "concept2"
    if hevy.completed_at is not None and hevy.completed_at < concept2_finish:
        completed_at = hevy.completed_at
        completion_source = "hevy"
    for finish in (concept2_finish, completed_at):
        if not (
            datetime.fromtimestamp(rich.start_time, UTC)
            <= finish - timedelta(seconds=candidate.duration_seconds)
            <= finish
            <= datetime.fromtimestamp(rich.end_time, UTC)
        ):
            msg = "Reconciled effort lies outside the Hevy Workout"
            raise ValueError(msg)
    return completed_at, completion_source
