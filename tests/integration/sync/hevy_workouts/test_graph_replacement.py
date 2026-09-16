"""Obsolete-chart cleanup participates in durable sync retries and completion."""

from unittest.mock import MagicMock

from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder
from tests.integration.sync.hevy_workouts.test_workflow import (
    setup_sync,
    _native_corrections,
    _recording_with_strokes,
)


def test_cleanup_failure_retries_without_rewriting_results(store, tmp_path):
    sync, tc, workout = setup_sync(store, tmp_path, cardio=True)
    _native_corrections(sync)
    sync.deps.concept2 = MagicMock()
    sync.deps.concept2.results.return_value = [_recording_with_strokes()]
    sync.review._cardio_graphs = CardioGraphBuilder(lambda _: None)
    tc.attachments.attach_graph.return_value = {"name": "verified"}
    tc.attachments.retain_graphs.side_effect = RuntimeError("Cleanup failed")
    first = sync.run("w1")
    assert first["workouts"][0]["status"] == "failed"
    assert "Cleanup failed" in first["workouts"][0]["error"]
    tc.workouts.mark_as_completed.assert_not_called()
    assert tc.attachments.attach_graph.called
    tc.attachments.retain_graphs.side_effect = None
    second = sync.run("w1")
    assert second["ok"], second
    assert workout.state == "completed"
    assert tc.workouts.update_workout_item.call_count == 1
    assert tc.attachments.retain_graphs.call_count == 2
