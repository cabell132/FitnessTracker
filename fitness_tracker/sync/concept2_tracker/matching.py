"""Match Concept2 recordings to performed Hevy Sets using explicit timing evidence."""

from datetime import UTC, datetime, timedelta
from pydantic import BaseModel

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.apis.concept2.timing import (
    StrokeTimingEstimate,
    proposal_stroke_timing,
)


class Recording(BaseModel):
    """One source effort with its original result identity and exact measurements."""

    key: str
    result_id: int
    position: int
    machine: str
    distance_meters: int
    duration_seconds: float
    completed_at: datetime | None
    timing_estimate: StrokeTimingEstimate | None = None


class SetMatch(BaseModel):
    """Reviewable candidates for one positional Hevy Set; null selection needs judgment."""

    exercise_index: int
    set_index: int
    source_set_id: str
    candidates: list[Recording]
    selected: str | None = None
    reason: str


def machine_type(title: str, template_id: str = "") -> str | None:
    """Identify Concept2-capable cardio without mistaking strength rows for rowing.

    Args:
        title (str): Hevy exercise title.
        template_id (str): Hevy exercise template identity.

    Returns:
        str | None: Result of the operation.
    """
    title = title.strip().lower()
    if template_id == "0222DB42" or title in {
        "row",
        "rowing",
        "rowing machine",
        "row erg",
        "rowerg",
    }:
        return "rower"
    if "ski" in title and "erg" in title:
        return "skierg"
    if template_id == "D8F7F851" or title in {"cycling", "bike erg", "bikeerg"}:
        return "bike"
    return None


def recorded_efforts(document: ResultDocument) -> list[Recording]:
    """Derive finishes backward from source end only when intervening rest is known.

    Args:
        document (ResultDocument): Fresh Concept2 result and samples.

    Returns:
        list[Recording]: Result of the operation.
    """
    result = document.result
    efforts = result.efforts()
    end = result.utc_end()
    rows = []
    for position in reversed(range(len(efforts))):
        effort = efforts[position]
        rows.append(
            Recording(
                key=f"{result.id}:{position}",
                result_id=result.id,
                position=position,
                machine="rower" if result.type in {"slides", "dynamic"} else result.type,
                distance_meters=effort.distance,
                duration_seconds=effort.time / 10,
                completed_at=end,
                timing_estimate=proposal_stroke_timing(document, position),
            )
        )
        if position:
            rest = efforts[position - 1].rest_time
            end = (
                end - timedelta(seconds=(effort.time + rest) / 10)
                if end and rest is not None
                else None
            )
    return list(reversed(rows))


def match_recordings(workout: WebWorkout, documents: list[ResultDocument]) -> list[SetMatch]:
    """Suggest only unique close matches; retain ambiguous candidates for Agent review.

    Args:
        workout (WebWorkout): Rich performed Workout.
        documents (list[ResultDocument]): Fresh Concept2 result documents.

    Returns:
        list[SetMatch]: Result of the operation.
    """
    recordings = [effort for document in documents for effort in recorded_efforts(document)]
    start = datetime.fromtimestamp(workout.start_time, UTC)
    end = datetime.fromtimestamp(workout.end_time, UTC)
    result = []
    for exercise_index, exercise in enumerate(workout.exercises):
        machine = machine_type(exercise.title, exercise.exercise_template_id)
        if machine is None:
            continue
        for effort in exercise.sets:
            candidates = [
                recording
                for recording in recordings
                if recording.machine == machine
                and (recording.completed_at is None or start <= recording.completed_at <= end)
            ]
            close = [
                r
                for r in candidates
                if r.completed_at
                and effort.completed_at
                and abs((r.completed_at - effort.completed_at).total_seconds()) <= 120
                and abs(r.distance_meters - (effort.distance_meters or 0))
                <= max(20, r.distance_meters * 0.1)
                and _duration_matches(r, effort.duration_seconds or 0)
            ]
            selected = close[0].key if len(close) == 1 else None
            result.append(
                SetMatch(
                    exercise_index=exercise_index,
                    set_index=effort.index,
                    source_set_id=effort.id,
                    candidates=candidates,
                    selected=selected,
                    reason="unique machine/time/distance/duration match"
                    if selected
                    else "review candidates"
                    if candidates
                    else "no corresponding recording",
                )
            )
    # A source effort cannot explain two performed Sets; do not greedily choose one.
    selected_keys = [row.selected for row in result if row.selected]
    for row in result:
        if row.selected and selected_keys.count(row.selected) > 1:
            row.selected = None
            row.reason = "recording also matches another Set"
    _check_order(result)
    return result


def _duration_matches(recording: Recording, seconds: float) -> bool:
    durations = [recording.duration_seconds]
    if recording.timing_estimate is not None:
        durations.append(recording.timing_estimate.duration_tenths / 10)
    return any(abs(duration - seconds) <= max(10, duration * 0.2) for duration in durations)


def _check_order(matches: list[SetMatch]) -> None:
    by_machine: dict[str, list[tuple[SetMatch, Recording]]] = {}
    for match in matches:
        if match.selected:
            chosen = next(c for c in match.candidates if c.key == match.selected)
            by_machine.setdefault(chosen.machine, []).append((match, chosen))
    for rows in by_machine.values():
        times = [c.completed_at for _, c in rows if c.completed_at is not None]
        if times != sorted(times):
            for match, _ in rows:
                match.selected = None
                match.reason = "Concept2 order conflicts with performed Set order; review required"
