"""Recorded interval samples stay aligned with exact work summaries."""

import json
from pathlib import Path

import pytest
from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.sync_review.cardio_graphs._recordings import RecordedEffort


def recording(machine):
    data = json.loads(
        (Path(__file__).parent / "fixtures" / f"{machine}-intervals.json").read_text()
    )
    return ResultDocument.parse(data["result"], data["strokes"])


@pytest.mark.parametrize(("machine", "counts"), [("skierg", [62, 49, 33]), ("rower", [59, 59, 58])])
def test_real_interval_recordings_exclude_samples_past_each_finish(machine, counts):
    doc = recording(machine)
    original = json.dumps(doc.raw_strokes)
    efforts = [RecordedEffort(1, i, doc, None, position=i) for i in range(3)]
    assert [len(e.samples) for e in efforts] == counts
    for effort, summary in zip(efforts, doc.result.workout.intervals, strict=True):
        assert effort.distance == summary.distance
        assert effort.seconds == summary.time / 10
        assert effort.samples.seconds.max() <= effort.seconds
        assert effort.samples.distance.max() <= effort.distance
        assert effort.samples.seconds.iloc[0] < 1
    assert json.dumps(doc.raw_strokes) == original


@pytest.mark.parametrize(
    "problem",
    ["missing_interval", "extra_reset", "duplicate_time", "distance_reversal", "position"],
)
def test_ambiguous_or_invalid_interval_samples_are_rejected(problem):
    doc = recording("skierg")
    rows = doc.raw_strokes["data"]
    position = 0
    if problem == "missing_interval":
        del rows[113:]
    elif problem == "extra_reset":
        rows[10]["t"] = 0
    elif problem == "duplicate_time":
        rows[10]["t"] = rows[9]["t"]
    elif problem == "distance_reversal":
        rows[10]["d"] = 0
    else:
        position = 3
    with pytest.raises(ValueError, match=r"interval|increase"):
        RecordedEffort(1, 0, doc, None, position=position)


def test_interval_recording_without_distance_samples_uses_elapsed_time():
    doc = recording("skierg")
    for row in doc.raw_strokes["data"]:
        del row["d"]
    effort = RecordedEffort(1, 0, doc, None, position=1)
    assert effort.samples.distance.isna().all()
    assert effort.samples.seconds.max() <= 74.8
