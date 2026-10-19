"""Reviewed estimates of work time after a late Concept2 interval start."""

import hashlib
import json
from decimal import Decimal, InvalidOperation
from itertools import pairwise

from pydantic import BaseModel, ConfigDict, TypeAdapter

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.concept2.types import NonnegativeInt, PositiveInt


class StrokeTimingSelection(BaseModel):
    """A reviewed calibration interval tied to one immutable source snapshot."""

    model_config = ConfigDict(extra="forbid")

    reference_position: NonnegativeInt
    source_fingerprint: str


class StrokeTimingEstimate(BaseModel):
    """Derived work duration and the stroke readings that justify it."""

    reference_position: NonnegativeInt
    first_stroke_tenths: NonnegativeInt
    reference_first_stroke_tenths: NonnegativeInt
    removed_idle_tenths: PositiveInt
    duration_tenths: PositiveInt
    source_fingerprint: str


class _Stroke(BaseModel):
    t: NonnegativeInt
    d: NonnegativeInt


def timing_fingerprint(document: ResultDocument) -> str:
    """Hash the complete saved result and stroke JSON, including unused fields.

    Args:
        document (ResultDocument): Validated Concept2 source and unmodified JSON.

    Returns:
        str: Stable SHA-256 digest for this source snapshot.
    """
    source = {"raw_result": document.raw_result, "raw_strokes": document.raw_strokes}
    encoded = json.dumps(source, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def estimate_stroke_timing(
    document: ResultDocument, position: int, selection: StrokeTimingSelection
) -> StrokeTimingEstimate:
    """Estimate work duration from a reviewed normal-start interval.

    The Concept2 finish and raw source stay unchanged. This is an estimate because
    the first recorded stroke follows the actual start by an unknown small delay.

    Args:
        document (ResultDocument): Source result and strokes to inspect.
        position (int): Target interval position in the recording.
        selection (StrokeTimingSelection): Reviewed reference and source fingerprint.

    Returns:
        StrokeTimingEstimate: Derived duration with its supporting stroke readings.

    Raises:
        ValueError: If the selection is stale or stroke evidence is unsafe or incomplete.
    """
    fingerprint = timing_fingerprint(document)
    if selection.source_fingerprint != fingerprint:
        msg = "Stroke timing selection is stale for this recording."
        raise ValueError(msg)

    source, segments = _validated_source(document, position, selection.reference_position)
    intervals = source.result.workout.intervals
    reference = selection.reference_position
    first = segments[position][0].t
    normal_first = segments[reference][0].t
    if not 0 < normal_first <= 20:
        msg = "Reference interval lacks a normal early first stroke."
        raise ValueError(msg)
    removed = first - normal_first
    duration = intervals[position].time - removed
    if removed <= 0 or duration <= 0:
        msg = "Selected stroke readings do not yield a positive corrected duration."
        raise ValueError(msg)
    return StrokeTimingEstimate(
        reference_position=reference,
        first_stroke_tenths=first,
        reference_first_stroke_tenths=normal_first,
        removed_idle_tenths=removed,
        duration_tenths=duration,
        source_fingerprint=fingerprint,
    )


def applied_stroke_timing(
    document: ResultDocument, position: int, duration_seconds: float
) -> StrokeTimingEstimate | None:
    """Reconstruct an applied estimate from the linked canonical work duration.

    An exact recorded duration needs no stroke calibration. A different duration
    must match a safe normal-start reference in the current source recording.

    Args:
        document (ResultDocument): Current raw Concept2 result and strokes.
        position (int): Work interval position in the recording.
        duration_seconds (float): Canonical linked Set duration in seconds.

    Returns:
        StrokeTimingEstimate | None: Validated estimate, or None for recorded time.

    Raises:
        ValueError: If the duration is invalid or cannot be justified by strokes.
    """
    tenths = _canonical_duration_tenths(duration_seconds)
    source = ResultDocument.parse(document.raw_result, document.raw_strokes)
    efforts = source.result.efforts()
    if type(position) is not int or position < 0 or position >= len(efforts):
        msg = "Interval position must identify a recorded effort."
        raise ValueError(msg)
    if tenths == efforts[position].time:
        return None

    fingerprint = timing_fingerprint(source)
    for reference in range(len(efforts)):
        if reference == position:
            continue
        try:
            estimate = estimate_stroke_timing(
                source,
                position,
                StrokeTimingSelection(reference_position=reference, source_fingerprint=fingerprint),
            )
        except ValueError:
            continue
        if estimate.duration_tenths == tenths:
            return estimate
    msg = "Canonical duration has no valid stroke timing estimate in this recording."
    raise ValueError(msg)


def _canonical_duration_tenths(duration_seconds: float) -> int:
    try:
        seconds = Decimal(str(duration_seconds))
    except InvalidOperation as error:
        msg = "Canonical duration must be a positive finite number of tenths."
        raise ValueError(msg) from error
    tenths = seconds * 10
    if not seconds.is_finite() or seconds <= 0 or tenths != tenths.to_integral_value():
        msg = "Canonical duration must be a positive finite number of tenths."
        raise ValueError(msg)
    return int(tenths)


def proposal_stroke_timing(document: ResultDocument, position: int) -> StrokeTimingEstimate | None:
    """Identify a plausible late start for matching and automatic reconciliation.

    Args:
        document (ResultDocument): Source result and strokes to inspect.
        position (int): Target interval position in the recording.

    Returns:
        StrokeTimingEstimate | None: Plausible estimate, or None when evidence is insufficient.
    """
    if type(position) is not int or position <= 0:
        return None
    try:
        estimate = estimate_stroke_timing(
            document,
            position,
            StrokeTimingSelection(
                reference_position=0, source_fingerprint=timing_fingerprint(document)
            ),
        )
        reference_time = (
            ResultDocument.parse(document.raw_result, document.raw_strokes)
            .result.workout.intervals[0]
            .time
        )
        if estimate.first_stroke_tenths <= 20:
            return None
        if abs(estimate.duration_tenths - reference_time) > reference_time * 0.2:
            return None
    except ValueError:
        return None
    return estimate


def _validated_source(
    document: ResultDocument, position: int, reference: int
) -> tuple[ResultDocument, list[list[_Stroke]]]:
    if type(position) is not int or position < 0:
        msg = "Interval position must be a nonnegative integer."
        raise ValueError(msg)
    # Reparse the raw snapshot so the validated interval summary cannot disagree
    # with a raw source that was mutated after ResultDocument.parse.
    source = ResultDocument.parse(document.raw_result, document.raw_strokes)
    result = source.result
    if (
        result.type not in {"rower", "dynamic", "slides"}
        or result.workout_type != "FixedDistanceInterval"
    ):
        msg = "Stroke timing requires fixed-distance rowing intervals."
        raise ValueError(msg)
    intervals = result.workout.intervals
    if position >= len(intervals) or reference >= len(intervals) or position == reference:
        msg = "Target and reference must be distinct recorded intervals."
        raise ValueError(msg)
    if any(interval.time <= 0 or interval.distance <= 0 for interval in intervals):
        msg = "Every work interval needs positive time and distance."
        raise ValueError(msg)
    segments = _stroke_segments(source, len(intervals))
    for interval, segment in zip(intervals, segments, strict=True):
        _validate_segment(segment, interval.time, interval.distance)
    return source, segments


def _stroke_segments(document: ResultDocument, expected_count: int) -> list[list[_Stroke]]:
    if document.raw_strokes is None:
        msg = "Stroke timing needs recorded strokes."
        raise ValueError(msg)
    strokes = TypeAdapter(list[_Stroke]).validate_python(document.raw_strokes.get("data"))
    if not strokes:
        msg = "Stroke timing needs recorded strokes."
        raise ValueError(msg)
    segments = [[strokes[0]]]
    for previous, stroke in pairwise(strokes):
        if stroke.t < previous.t or stroke.d < previous.d:
            segments.append([])
        segments[-1].append(stroke)
    if len(segments) != expected_count:
        msg = "Stroke segment count does not match the work intervals."
        raise ValueError(msg)
    return segments


def _validate_segment(strokes: list[_Stroke], duration: int, distance: int) -> None:
    if len(strokes) < 2 or not 0 < strokes[0].d <= 50 or strokes[0].t >= duration:
        msg = "Stroke segment lacks a usable early reading."
        raise ValueError(msg)
    if any(a.t >= b.t or a.d > b.d for a, b in pairwise(strokes)):
        msg = "Stroke times and distances must increase within each interval."
        raise ValueError(msg)
    if any(stroke.t > duration or stroke.d > distance * 10 for stroke in strokes[:-1]):
        msg = "Stroke readings exceed the interval finish."
        raise ValueError(msg)
    last = strokes[-1]
    if last.t > duration + 100 or last.d > distance * 10 + 200:
        msg = "Final stroke is too far beyond the interval finish."
        raise ValueError(msg)
