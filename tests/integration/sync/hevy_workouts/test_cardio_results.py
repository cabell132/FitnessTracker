"""Cardio correction, attachment and retry behavior through the sync interface."""

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock
import json
import pytest

from fitness_tracker.apis.hevy_app.types import Workout as HevyWorkout
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.apis.true_coach.types import Workout as TCWorkout, WorkoutItem, WorkoutResponse
from fitness_tracker.database.models.hevy_app import HevyAppExercise
from fitness_tracker.database.models.tracker import Workout, Sets
from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync.hevy_workouts.workflow import HevyWorkoutSync
from tests.unit.apis.hevy_app.test_workouts import _workout_payload
from tests.unit.apis.hevy_app.test_workout_metadata import rich_workout


from tests.integration.sync.hevy_workouts.sync_support import (
    setup_sync,
    _native_corrections,
    _recording_with_strokes,
)


def test_concept2_failure_keeps_import_and_never_calls_truecoach(store, tmp_path):
    sync, tc, _ = setup_sync(store, tmp_path, cardio=True)
    result = sync.run("w1")
    assert result["workouts"][0]["status"] == "failed"
    assert store.query_one(Workout, hevy_app_id="w1") is not None
    assert store.query_one(Sets, index=0).distance_meters == 1000
    tc.workouts.inspect.assert_not_called()
    assert sync.progress.pending() == ["w1"]


@pytest.mark.parametrize(
    "timing",
    [
        ("2026-01-01T00:30:00.117Z", "2026-01-01T00:30:00Z", "concept2", "@30:00"),
        ("2026-01-01T00:29:45.117Z", "2026-01-01T00:29:45.117Z", "hevy", "@29:45"),
    ],
)
def test_concept2_corrects_hevy_and_exact_database_then_syncs_results(store, tmp_path, timing):
    hevy_finish, expected_finish, completion_source, elapsed = timing
    sync, tc, _ = setup_sync(store, tmp_path, cardio=True)
    web = _native_corrections(sync)
    web.rich["exercises"][0]["sets"][0]["completed_at"] = hevy_finish
    tc.attachments.attach_graph.return_value = {"name": "verified-pace"}
    sync.deps.concept2 = MagicMock()
    sync.deps.concept2.results.return_value = [_recording_with_strokes()]
    # Missing health exports are represented by the reader's existing None contract.
    from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder

    sync.review._cardio_graphs = CardioGraphBuilder(lambda _: None)
    result = sync.run("w1")
    assert result["workouts"][0]["status"] == "complete", result
    stored = store.query_one(Sets, index=0)
    assert (
        stored.distance_meters,
        stored.duration_seconds,
        stored.completion_source,
        stored.completed_at.replace(tzinfo=UTC),
    ) == (1001, 240.5, completion_source, datetime.fromisoformat(expected_finish))
    assert (
        datetime.fromisoformat(web.rich["exercises"][0]["sets"][0]["completed_at"]),
        web.rich["exercises"][0]["sets"][0]["duration_seconds"],
    ) == (
        datetime.fromisoformat(expected_finish),
        241,
    )
    assert "@4:00.3 min/km" in tc.workouts.update_workout_item.call_args.args[1].result
    assert elapsed in tc.workouts.update_workout_item.call_args.args[1].result
    assert tc.attachments.attach_graph.called
    # Rerunning sees the regenerated native Set ID and performs no second native PUT.
    before = len([c for c in web.calls if c["method"] == "PUT"])
    assert sync.run("w1")["workouts"][0]["status"] == "complete"
    assert (
        len([c for c in web.calls if c["method"] == "PUT"]),
        tc.workouts.mark_as_completed.call_count,
    ) == (before, 1)


def test_upload_failure_retries_without_completing_workout(store, tmp_path):
    from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder

    sync, tc, workout = setup_sync(store, tmp_path, cardio=True)
    sync.deps.concept2 = MagicMock()
    sync.deps.concept2.results.return_value = []
    data = (
        "Date/Time,Heart Rate [Avg] (count/min),Heart Rate [Min] (count/min),Heart Rate [Max] (count/min)\n"
        + "".join(f"2026-01-01 00:{minute:02d}:00,120,110,130\n" for minute in range(26, 32))
    ).encode()
    sync.review._cardio_graphs = CardioGraphBuilder(lambda _: data)
    tc.attachments.attach_graph.side_effect = RuntimeError("upload failed")
    first = sync.run("w1")
    assert first["workouts"][0]["status"] == "failed", first
    assert "upload failed" in first["workouts"][0]["error"]
    tc.workouts.mark_as_completed.assert_not_called()
    tc.attachments.attach_graph.side_effect = None
    tc.attachments.attach_graph.return_value = {"name": "verified-graph"}
    second = sync.run("w1")
    assert second["workouts"][0]["status"] == "complete", second
    assert workout.state == "completed"
    assert tc.workouts.update_workout_item.call_count == 1


@pytest.mark.parametrize("hevy_finish", ["2026-01-01T00:30:00.117Z", "2026-01-01T00:29:45Z"])
def test_changed_native_id_without_timing_cannot_reuse_concept2_authority(
    store, tmp_path, hevy_finish
):
    from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder

    sync, tc, _ = setup_sync(store, tmp_path, cardio=True)
    web = _native_corrections(sync)
    web.rich["exercises"][0]["sets"][0]["completed_at"] = hevy_finish
    sync.deps.concept2 = MagicMock()
    sync.deps.concept2.results.return_value = [_recording_with_strokes()]
    sync.review._cardio_graphs = CardioGraphBuilder(lambda _: None)
    tc.attachments.attach_graph.return_value = {"name": "verified-pace"}
    assert sync.run("w1")["ok"]
    writes = tc.workouts.update_workout_item.call_count
    web.rich["exercises"][0]["sets"][0].update(id="unrecognized", completed_at=None)
    result = sync.run("w1")
    assert not result["ok"]
    assert "Native Set identity changed" in result["workouts"][0]["error"]
    assert tc.workouts.update_workout_item.call_count == writes
