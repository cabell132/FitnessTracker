"""Translate positional public edits onto a complete, verified v2 workout snapshot."""

from datetime import UTC, datetime

from pydantic import AwareDatetime, BaseModel, Field, JsonValue

from fitness_tracker.apis.hevy_app.types import Exercise, Workout
from fitness_tracker.apis.hevy_app.web.models import WebWorkout


class EditableSet(BaseModel):
    """Writable set fields, including metadata absent from the public API."""

    index: int
    type: str = Field(validation_alias="indicator")
    weight_kg: float | None
    reps: int | None
    distance_meters: float | None
    duration_seconds: float | None
    rpe: float | None
    custom_metric: float | None
    completed_at: str | None
    geospatial_data: JsonValue = None


class EditableExercise(BaseModel):
    """Writable exercise fields with the native rest-setting spelling."""

    title: str
    exercise_template_id: str
    rest_timer_seconds: int | None = Field(validation_alias="rest_seconds")
    notes: str | None
    superset_id: int | None
    # Hevy stopped returning this on 2026-12-12; preserve it only when present.
    volume_doubling_enabled: bool | None = None
    sets: list[EditableSet]


class EditableWorkout(BaseModel):
    """Require preservation-critical metadata rather than inventing defaults."""

    workout_id: str = Field(validation_alias="id")
    title: str = Field(validation_alias="name")
    description: str | None = None
    start_time: int
    end_time: int
    is_private: bool
    apple_watch: bool
    wearos_watch: bool
    is_biometrics_public: bool
    include_warmup_sets: bool
    media: list[JsonValue]
    gym: JsonValue
    biometrics: JsonValue = None
    routine_id: str | None = None
    exercises: list[EditableExercise]


def _unix(value: str) -> int:
    date = datetime.fromisoformat(value)
    if date.tzinfo is None:
        message = "Workout dates must include a timezone"
        raise ValueError(message)
    return int(date.timestamp())


def prepare_update(
    current: EditableWorkout, baseline: Workout, desired: Workout
) -> EditableWorkout:
    """Overlay changed public fields while retaining richer historical values.

    Args:
        current (EditableWorkout): Fresh rich snapshot.
        baseline (Workout): Fresh public snapshot used to detect requested edits.
        desired (Workout): Caller's edited public workout.

    Returns:
        EditableWorkout: Native update preserving fields absent from public data.

    Raises:
        ValueError: If identity, version, or positional structure is ambiguous.
    """
    if current.workout_id != baseline.id or desired.id != baseline.id:
        message = "Workout ID mismatch"
        raise ValueError(message)
    if datetime.fromisoformat(desired.updated_at) != datetime.fromisoformat(baseline.updated_at):
        message = "Workout changed since it was read"
        raise ValueError(message)
    if not len(current.exercises) == len(baseline.exercises) == len(desired.exercises):
        message = "Workout edits cannot add, remove, or reorder exercise blocks"
        raise ValueError(message)
    result = current.model_copy(deep=True)
    for field in ["title", "description"]:
        if getattr(desired, field) != getattr(baseline, field):
            setattr(result, field, getattr(desired, field))
    for field in ["start_time", "end_time"]:
        if _unix(getattr(desired, field)) != _unix(getattr(baseline, field)):
            setattr(result, field, _unix(getattr(desired, field)))
    for index, (rich, old, new) in enumerate(
        zip(result.exercises, baseline.exercises, desired.exercises, strict=True)
    ):
        _edit_exercise(rich, old, new, index)
    return result


def _edit_exercise(  # noqa: PLR0913
    rich: EditableExercise, old: Exercise, new: Exercise, index: int
) -> None:
    if (
        old.index != index
        or new.index != index
        or rich.exercise_template_id != old.exercise_template_id
    ):
        message = "Workout exercise positions do not match the current snapshot"
        raise ValueError(message)
    if not len(rich.sets) == len(old.sets) == len(new.sets):
        message = "Workout edits cannot add, remove, or reorder sets"
        raise ValueError(message)
    for field in ["title", "exercise_template_id", "notes", "superset_id"]:
        if getattr(new, field) != getattr(old, field):
            setattr(rich, field, getattr(new, field))
    for position, (target, source, edited) in enumerate(
        zip(rich.sets, old.sets, new.sets, strict=True)
    ):
        if source.index != position or edited.index != position or target.index != position:
            message = "Workout set positions do not match the current snapshot"
            raise ValueError(message)
        for field in ["type", "weight_kg", "reps", "distance_meters", "duration_seconds", "rpe"]:
            if getattr(edited, field) != getattr(source, field):
                setattr(target, field, getattr(edited, field))


class SetCorrection(BaseModel):
    """Reviewed Concept2 correction scoped to one stable source Set identity."""

    exercise_index: int = Field(ge=0)
    set_index: int = Field(ge=0)
    source_set_id: str
    distance_meters: int = Field(ge=0)
    duration_seconds: float = Field(ge=0, allow_inf_nan=False)
    completed_at: AwareDatetime
    recording_key: str
    recorded_duration_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)


def prepare_corrections(
    current: EditableWorkout, expected: WebWorkout, corrections: list[SetCorrection]
) -> EditableWorkout:
    """Build a native edit from reviewed identities without altering unrelated fields.

    Args:
        current (EditableWorkout): Current editable native snapshot.
        expected (WebWorkout): Reviewed source identity and metadata.
        corrections (list[SetCorrection]): Reviewed exact Concept2 corrections.

    Returns:
        EditableWorkout: Result of the operation.

    Raises:
        ValueError: If evidence is missing, inconsistent, or requires review.
    """
    intended = current.model_copy(deep=True)
    seen = set()
    for correction in corrections:
        key = (correction.exercise_index, correction.set_index)
        if key in seen:
            msg = "Duplicate Set correction"
            raise ValueError(msg)
        seen.add(key)
        position = _correction_position(expected, correction)
        exercise = intended.exercises[correction.exercise_index]
        row = exercise.sets[position]
        row.distance_meters = correction.distance_meters
        row.duration_seconds = int(correction.duration_seconds + 0.5)
        row.completed_at = (
            correction.completed_at.astimezone(UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        marker = f"Concept2Result: {correction.recording_key} "
        notes: list[str] = [
            line for line in (exercise.notes or "").splitlines() if not line.startswith(marker)
        ]
        notes.append(_correction_note(correction))
        exercise.notes = "\n".join(notes)
    return intended


def _correction_note(correction: SetCorrection) -> str:
    note = (
        f"Concept2Result: {correction.recording_key} "
        f"— {correction.distance_meters}m in {correction.duration_seconds:g}s"
    )
    if correction.recorded_duration_seconds is not None:
        note += (
            " (estimated from first stroke; "
            f"recorded {correction.recorded_duration_seconds:g}s; clock timing approximate)"
        )
    return note


def _correction_position(expected: WebWorkout, correction: SetCorrection) -> int:
    original = expected.exercises[correction.exercise_index]
    position = next(
        (
            i
            for i, row in enumerate(original.sets)
            if row.index == correction.set_index and row.id == correction.source_set_id
        ),
        None,
    )
    if position is None:
        msg = "Correction source Set identity changed"
        raise ValueError(msg)
    timestamp = correction.completed_at.timestamp()
    if not expected.start_time <= timestamp <= expected.end_time:
        msg = "Concept2 completion falls outside the Workout"
        raise ValueError(msg)
    return position
