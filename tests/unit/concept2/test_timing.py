"""Review-only stroke timing estimates for Concept2 rowing intervals."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.concept2.timing import (
    StrokeTimingSelection,
    applied_stroke_timing,
    estimate_stroke_timing,
    proposal_stroke_timing,
    timing_fingerprint,
)


@pytest.fixture
def recording() -> ResultDocument:
    return ResultDocument.parse(
        {
            "id": 123,
            "user_id": 42,
            "type": "rower",
            "date": "2026-09-17 08:00:00",
            "workout_type": "FixedDistanceInterval",
            "distance": 1200,
            "time": 4064,
            "workout": {
                "intervals": [
                    {"distance": 400, "time": 1200},
                    {"distance": 400, "time": 1463},
                    {"distance": 400, "time": 1401},
                ]
            },
            "extra": {"keep": True},
        },
        {
            "data": [
                {"t": 6, "d": 20, "p": 1500},
                {"t": 1190, "d": 3950, "p": 1500},
                {"t": 1206, "d": 4020, "p": 1500},
                {"t": 260, "d": 22, "p": 1500},
                {"t": 1000, "d": 2600, "p": 1500},
                {"t": 1469, "d": 4028, "p": 1500},
                {"t": 197, "d": 24, "p": 1500},
                {"t": 1000, "d": 2800, "p": 1500},
                {"t": 1408, "d": 4015, "p": 1500},
            ],
            "extra": "keep",
        },
    )


def _selection(recording: ResultDocument, reference: int = 0) -> StrokeTimingSelection:
    return StrokeTimingSelection(
        reference_position=reference, source_fingerprint=timing_fingerprint(recording)
    )


def test_late_starts_use_same_recording_normal_reference_without_mutating_source(
    recording: ResultDocument,
) -> None:
    before = deepcopy((recording.raw_result, recording.raw_strokes))

    second = estimate_stroke_timing(recording, 1, _selection(recording))
    third = estimate_stroke_timing(recording, 2, _selection(recording))

    assert (second.removed_idle_tenths, second.duration_tenths) == (254, 1209)
    assert (third.removed_idle_tenths, third.duration_tenths) == (191, 1210)
    assert (second.first_stroke_tenths, second.reference_first_stroke_tenths) == (260, 6)
    assert (recording.raw_result, recording.raw_strokes) == before


def test_applied_timing_distinguishes_recorded_and_corrected_duration(
    recording: ResultDocument,
) -> None:
    before = deepcopy((recording.raw_result, recording.raw_strokes))

    assert applied_stroke_timing(recording, 1, 146.3) is None
    estimate = applied_stroke_timing(recording, 1, 120.9)

    assert estimate == estimate_stroke_timing(recording, 1, _selection(recording))
    assert (recording.raw_result, recording.raw_strokes) == before


def test_applied_timing_recovers_nondefault_normal_reference(recording: ResultDocument) -> None:
    recording.raw_strokes["data"][0]["t"] = 21
    recording.raw_strokes["data"][6]["t"] = 6

    estimate = applied_stroke_timing(recording, 1, 120.9)

    assert estimate is not None
    assert estimate.reference_position == 2
    assert estimate.reference_first_stroke_tenths == 6


def test_applied_timing_prefers_first_equivalent_normal_reference(
    recording: ResultDocument,
) -> None:
    recording.raw_strokes["data"][3]["t"] = 6

    estimate = applied_stroke_timing(recording, 2, 121.0)

    assert estimate is not None
    assert estimate.reference_position == 0
    assert estimate.removed_idle_tenths == 191


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf"), 120.91])
def test_applied_timing_rejects_invalid_canonical_duration(
    recording: ResultDocument, seconds: float
) -> None:
    with pytest.raises(ValueError, match="positive finite number of tenths"):
        applied_stroke_timing(recording, 1, seconds)


def test_applied_timing_rejects_unexplained_canonical_duration(
    recording: ResultDocument,
) -> None:
    with pytest.raises(ValueError, match="no valid stroke timing estimate"):
        applied_stroke_timing(recording, 1, 119.9)


def test_applied_timing_rejects_correction_after_source_changes(
    recording: ResultDocument,
) -> None:
    recording.raw_strokes["data"][3]["t"] += 1

    with pytest.raises(ValueError, match="no valid stroke timing estimate"):
        applied_stroke_timing(recording, 1, 120.9)


def test_proposal_only_identifies_plausible_late_starts(recording: ResultDocument) -> None:
    assert proposal_stroke_timing(recording, 0) is None
    assert proposal_stroke_timing(recording, 1).duration_tenths == 1209
    assert proposal_stroke_timing(recording, 2).duration_tenths == 1210
    recording.raw_strokes["data"][3]["t"] = 15
    assert proposal_stroke_timing(recording, 1) is None


def test_stale_fingerprint_covers_all_raw_fields(recording: ResultDocument) -> None:
    selection = _selection(recording)
    recording.raw_result["extra"]["keep"] = False
    with pytest.raises(ValueError, match="stale"):
        estimate_stroke_timing(recording, 1, selection)
    assert proposal_stroke_timing(recording, 1).source_fingerprint == timing_fingerprint(recording)


@pytest.mark.parametrize("field", ["raw_result", "raw_strokes"])
def test_fingerprint_changes_with_either_source(recording: ResultDocument, field: str) -> None:
    before = timing_fingerprint(recording)
    getattr(recording, field)["new_field"] = "new value"
    assert timing_fingerprint(recording) != before


@pytest.mark.parametrize("reference", [-1, True, 1.0])
def test_selection_requires_strict_nonnegative_reference(reference: object) -> None:
    with pytest.raises(ValidationError):
        StrokeTimingSelection(reference_position=reference, source_fingerprint="hash")


@pytest.mark.parametrize(("position", "reference"), [(0, 0), (3, 0), (1, 3)])
def test_invalid_positions_are_rejected(
    recording: ResultDocument, position: int, reference: int
) -> None:
    with pytest.raises(ValueError, match="distinct recorded intervals"):
        estimate_stroke_timing(recording, position, _selection(recording, reference))


def test_missing_early_distance_is_rejected(recording: ResultDocument) -> None:
    recording.raw_strokes["data"][3]["d"] = 200
    with pytest.raises(ValueError, match="early reading"):
        estimate_stroke_timing(recording, 1, _selection(recording))
    assert proposal_stroke_timing(recording, 1) is None


@pytest.mark.parametrize(("stroke_index", "change"), [(3, {"t": 1206}), (4, {"d": 10})])
def test_bad_segmentation_is_rejected(
    recording: ResultDocument, stroke_index: int, change: dict[str, int]
) -> None:
    recording.raw_strokes["data"][stroke_index].update(change)
    with pytest.raises(ValueError, match="segment count"):
        estimate_stroke_timing(recording, 1, _selection(recording))


def test_duplicate_stroke_time_is_rejected(recording: ResultDocument) -> None:
    recording.raw_strokes["data"][4]["t"] = 260
    with pytest.raises(ValueError, match="times and distances must increase"):
        estimate_stroke_timing(recording, 1, _selection(recording))


def test_equal_timestamp_at_distance_reset_is_a_boundary(recording: ResultDocument) -> None:
    recording.raw_strokes["data"][3]["t"] = 1206
    recording.raw_strokes["data"][4]["t"] = 1300

    estimate = estimate_stroke_timing(recording, 1, _selection(recording))

    assert estimate.first_stroke_tenths == 1206
    assert estimate.duration_tenths == 263


def test_unsafe_calibration_is_rejected(recording: ResultDocument) -> None:
    recording.raw_strokes["data"][0]["t"] = 21
    with pytest.raises(ValueError, match="normal early"):
        estimate_stroke_timing(recording, 1, _selection(recording))
    assert proposal_stroke_timing(recording, 1) is None


def test_unsupported_machine_and_workout_are_rejected(recording: ResultDocument) -> None:
    recording.raw_result["type"] = "skierg"
    with pytest.raises(ValueError, match="fixed-distance rowing"):
        estimate_stroke_timing(recording, 1, _selection(recording))


def test_malformed_stroke_readings_are_rejected(recording: ResultDocument) -> None:
    recording.raw_strokes["data"][3]["t"] = "260"
    with pytest.raises(ValidationError, match="Input should be a valid integer"):
        estimate_stroke_timing(recording, 1, _selection(recording))
    assert proposal_stroke_timing(recording, 1) is None


def test_nonterminal_out_of_bounds_stroke_is_rejected(recording: ResultDocument) -> None:
    recording.raw_strokes["data"][4]["d"] = 4010
    with pytest.raises(ValueError, match="exceed"):
        estimate_stroke_timing(recording, 1, _selection(recording))


def test_implausible_duration_does_not_get_proposed(recording: ResultDocument) -> None:
    recording.raw_result["workout"]["intervals"][1]["time"] = 1900
    assert estimate_stroke_timing(recording, 1, _selection(recording)).duration_tenths == 1646
    assert proposal_stroke_timing(recording, 1) is None
