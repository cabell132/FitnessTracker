"""Apply reviewed Concept2 correspondences while preserving original Hevy evidence."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.apis.hevy_app.workout_update import SetCorrection
from fitness_tracker.database import Store
from fitness_tracker.database.tx import Tx
from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.database.models.hevy_app import HevyAppWorkoutItem
from fitness_tracker.database.models.tracker import WorkoutItem, Sets
from fitness_tracker.sync.concept2_tracker.matching import SetMatch, Recording
from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.concept2.timing import (
    StrokeTimingSelection,
    estimate_stroke_timing,
)


def reconcile(  # noqa: PLR0913 - Timing choices are separate from recording correspondence.
    store: Store,
    rich: WebWorkout,
    mapping: tuple[list[SetMatch], dict[str, str]],
    *,
    timing_choices: dict[str, StrokeTimingSelection | None] | None = None,
    early_start_approvals: dict[str, str] | None = None,
) -> list[SetCorrection]:
    """Validate the entire mapping before atomically replacing measurements and timing.

    Args:
        store (Store): Configured main database.
        rich (WebWorkout): Matching rich website evidence.
        mapping (tuple[list[SetMatch], dict[str, str]]): Candidate matches and
            reviewed source selections.
        timing_choices (dict[str, StrokeTimingSelection | None] | None): Optional overrides;
            null retains the recorded duration.
        early_start_approvals (dict[str, str] | None): Recording keys and Athlete
            reasons permitting an effort to start before Hevy logging began.
            Finish times must still be within the unchanged Workout bounds.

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
            if candidate.key in used:
                msg = "Concept2 recording cannot map to multiple Sets"
                raise ValueError(msg)
            used.add(candidate.key)
            corrections.append(
                _replace(
                    tx,
                    rich,
                    (match, candidate, _timing_choice(candidate, timing_choices)),
                    allow_early_start=candidate.key in (early_start_approvals or {}),
                )
            )
        _validate_recording_decisions(used, timing_choices, early_start_approvals)
    return corrections


def _validate_recording_decisions(
    used: set[str],
    timing_choices: dict[str, StrokeTimingSelection | None] | None,
    approvals: dict[str, str] | None,
) -> None:
    if unknown_timing := set(timing_choices or {}) - used:
        msg = f"Duration estimates require selected Concept2 recordings: {sorted(unknown_timing)}"
        raise ValueError(msg)
    if set(approvals or {}) - used:
        msg = "Early-start approvals require selected Concept2 recordings"
        raise ValueError(msg)
    if any(not reason.strip() for reason in (approvals or {}).values()):
        msg = "Concept2 early-start approval requires an Athlete reason"
        raise ValueError(msg)


def _timing_choice(
    candidate: Recording, choices: dict[str, StrokeTimingSelection | None] | None
) -> StrokeTimingSelection | Literal["recorded"] | None:
    if choices is not None and candidate.key in choices:
        return choices[candidate.key] or "recorded"
    return None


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


def _replace(  # noqa: PLR0913 - Approval stays explicit beside the reviewed recording selection.
    tx: Tx,
    rich: WebWorkout,
    selection: tuple[SetMatch, Recording, StrokeTimingSelection | Literal["recorded"] | None],
    *,
    allow_early_start: bool = False,
) -> SetCorrection:
    match, candidate, timing_choice = selection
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
    candidate = _estimated_candidate((source, result), candidate, timing_choice)
    completed_at, completion_source = _completion(
        rich, match, (candidate, source.duration_tenths / 10), allow_early_start=allow_early_start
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
        recorded_duration_seconds=source.duration_tenths / 10
        if candidate.duration_seconds != source.duration_tenths / 10
        else None,
    )


def _estimated_candidate(
    evidence: tuple[Concept2ResultSet, Concept2Result],
    candidate: Recording,
    choice: StrokeTimingSelection | Literal["recorded"] | None,
) -> Recording:
    source, result = evidence
    if choice == "recorded":
        return candidate
    saved = source.duration_estimate
    selected_estimate = saved or candidate.timing_estimate
    if choice is None and selected_estimate is not None:
        choice = StrokeTimingSelection(
            reference_position=selected_estimate.reference_position,
            source_fingerprint=selected_estimate.source_fingerprint,
        )
    if choice is None:
        return candidate
    document = ResultDocument.parse(result.raw_result, result.raw_strokes)
    estimate = estimate_stroke_timing(document, candidate.position, choice)
    if saved is not None and estimate.model_dump(
        exclude={"reference_position"}
    ) != saved.model_dump(exclude={"reference_position"}):
        msg = "Stored duration estimate differs from the reviewed stroke evidence"
        raise ValueError(msg)
    return candidate.model_copy(
        update={"duration_seconds": estimate.duration_tenths / 10, "timing_estimate": estimate}
    )


def _completion(  # noqa: PLR0913 - Only an explicit Athlete decision relaxes the start bound.
    rich: WebWorkout,
    match: SetMatch,
    evidence: tuple[Recording, float],
    *,
    allow_early_start: bool = False,
) -> tuple[datetime, str]:
    candidate, recorded_duration = evidence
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
        start = datetime.fromtimestamp(rich.start_time, UTC)
        effort_start = finish - timedelta(seconds=recorded_duration)
        if not (
            (allow_early_start or start <= effort_start)
            and start <= finish
            and effort_start <= finish <= datetime.fromtimestamp(rich.end_time, UTC)
        ):
            msg = "Reconciled effort lies outside the Hevy Workout"
            raise ValueError(msg)
    return completed_at, completion_source
