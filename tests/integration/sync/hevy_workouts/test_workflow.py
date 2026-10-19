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
    _performed_evidence,
    _prescription,
    _native_corrections,
    _recording_with_strokes,
)


def test_strength_sync_applies_and_verifies_without_extra_approval(store, tmp_path):
    sync, tc, workout = setup_sync(store, tmp_path)
    result = sync.run("w1")
    assert result["workouts"][0]["status"] == "complete", result
    assert workout.state == "completed"
    assert sync.progress.pending() == []
    tc.workouts.inspect_workout_item.assert_called()


def test_failed_result_write_is_durable_and_resumes_without_duplicate_sets(store, tmp_path):
    sync, tc, _workout = setup_sync(store, tmp_path)
    original = tc.workouts.update_workout_item.side_effect
    tc.workouts.update_workout_item.side_effect = RuntimeError("temporary failure")
    first = sync.run("w1")
    assert first["workouts"][0]["status"] == "failed"
    tc.workouts.mark_as_completed.assert_not_called()
    tc.workouts.update_workout_item.side_effect = original
    second = HevyWorkoutSync(sync.deps, tmp_path).run("w1")
    assert second["workouts"][0]["status"] == "complete", second
    assert len(store.query_all(Sets)) == 1


def test_ambiguous_targets_require_decision_before_any_result_write(store, tmp_path):
    sync, tc, _ = setup_sync(store, tmp_path)
    response = tc.workouts.inspect.return_value
    response.workout_items.append(
        response.workout_items[0].model_copy(update={"id": 5, "position": 2})
    )
    response.workouts[0].workout_item_ids.append(5)
    outcome = sync.run("w1")
    assert outcome["workouts"][0]["status"] == "review_required", outcome
    tc.workouts.update_workout_item.assert_not_called()
    path = sync.directory("w1") / "sync-decisions.json"
    decisions = json.loads(path.read_text())
    decisions["results"]["items"][0]["override_true_coach_workout_item_id"] = 4
    path.write_text(json.dumps(decisions))
    result = sync.run("w1", decisions_path=path)
    assert result["workouts"][0]["status"] == "complete", result
    assert tc.workouts.update_workout_item.call_args.args[0] == 4
    # Deliberately skipped target 5 is never marked complete.
    assert response.workout_items[1].state == "pending"


def test_discovery_advances_source_watermark_and_retries_without_events(store, tmp_path):
    from types import SimpleNamespace
    from fitness_tracker.apis.hevy_app.types import UpdatedWorkout
    from fitness_tracker.database.models.sync import SyncCheckpoint

    sync, tc, _ = setup_sync(store, tmp_path)
    with store.unit_of_work() as tx:
        tx.concept2.session.add(
            SyncCheckpoint(
                key="hevy.workout_events",
                source_watermark_at=datetime(2025, 12, 31, tzinfo=UTC),
                overlap_seconds=300,
            )
        )
    source = sync.deps.hevy.workouts.get_workout.return_value
    sync.deps.hevy.workouts.get_workout_events.return_value = SimpleNamespace(
        page_count=1, events=[UpdatedWorkout(type="updated", workout=source)]
    )
    update = tc.workouts.update_workout_item.side_effect
    tc.workouts.update_workout_item.side_effect = RuntimeError("retry")
    assert sync.run()["workouts"][0]["status"] == "failed"
    checkpoint = store.query_one(SyncCheckpoint, key="hevy.workout_events")
    assert checkpoint.source_watermark_at.replace(tzinfo=UTC) == datetime.fromisoformat(
        source.updated_at
    )
    sync.deps.hevy.workouts.get_workout_events.return_value.events = []
    tc.workouts.update_workout_item.side_effect = update
    assert HevyWorkoutSync(sync.deps, tmp_path).run()["workouts"][0]["status"] == "complete"


def test_changed_prescription_rejects_reviewed_decisions(store, tmp_path):
    sync, tc, _ = setup_sync(store, tmp_path)
    assert sync.run("w1", review_only=True)["ok"]
    path = sync.directory("w1") / "sync-decisions.json"
    tc.workouts.inspect.return_value.workout_items[0].info = "New prescription"
    result = sync.run("w1", decisions_path=path)
    assert result["workouts"][0]["status"] == "review_required"
    tc.workouts.update_workout_item.assert_not_called()


def test_exercise_replacement_updates_canonical_identity(store, tmp_path):
    from fitness_tracker.database.models.tracker import WorkoutItem as TrackerItem

    sync, _tc, _ = setup_sync(store, tmp_path)
    assert sync.run("w1", review_only=True)["ok"]
    public = sync.deps.hevy.workouts.get_workout.return_value.model_copy(deep=True)
    rich = sync.deps.result_workout_reader("w1").model_copy(deep=True)
    public.exercises[0].exercise_template_id = "replacement"
    rich.exercises[0].exercise_template_id = "replacement"
    with store.unit_of_work() as tx:
        tx.orm.add(
            HevyAppExercise(
                id="replacement", name="Exercise", type="weight_reps", equipment="machine"
            )
        )
    sync.deps.hevy.workouts.get_workout.return_value = public
    sync.deps.result_workout_reader = lambda _: rich
    sync.review._workout_reader = sync.deps.result_workout_reader
    result = sync.run("w1", review_only=True)
    assert result["ok"], result["workouts"][0].get("error")
    with store.unit_of_work() as tx:
        item = tx.orm.query(TrackerItem).filter(TrackerItem.hevy_app_id.is_not(None)).one()
        assert item.exercise.hevy_app_id == "replacement"


def test_removed_set_is_mirrored_without_removing_prescription(store, tmp_path):
    sync, tc, _ = setup_sync(store, tmp_path)
    assert sync.run("w1", review_only=True)["ok"]
    public = sync.deps.hevy.workouts.get_workout.return_value.model_copy(deep=True)
    rich = sync.deps.result_workout_reader("w1").model_copy(deep=True)
    public.exercises[0].sets.clear()
    rich.exercises[0].sets.clear()
    sync.deps.hevy.workouts.get_workout.return_value = public
    sync.deps.result_workout_reader = lambda _: rich
    sync.review._workout_reader = sync.deps.result_workout_reader
    sync.run("w1", review_only=True)
    assert store.query_all(Sets) == []
    tc.workouts.update_workout_item.assert_not_called()
    assert tc.workouts.inspect.return_value.workout_items[0].state == "pending"


def test_discovery_failure_does_not_starve_pending_workout(store, tmp_path):
    sync, tc, _ = setup_sync(store, tmp_path)
    assert sync.run("w1", review_only=True)["ok"]
    result = sync.run()  # Missing checkpoint blocks discovery, but not the existing retry.
    assert result["ok"] is False
    assert "checkpoint" in result["discovery_error"]
    assert result["workouts"][0]["status"] == "complete"
    tc.workouts.mark_as_completed.assert_called_once()


def test_deleted_event_preserves_truecoach_and_clears_source(store, tmp_path):
    from fitness_tracker.apis.hevy_app.types import DeletedWorkout
    from fitness_tracker.database.models.hevy_app import HevyAppWorkout

    sync, tc, _ = setup_sync(store, tmp_path)
    assert sync.run("w1")["ok"]
    from types import SimpleNamespace
    from fitness_tracker.database.models.sync import SyncCheckpoint

    with store.unit_of_work() as tx:
        tx.orm.add(
            SyncCheckpoint(
                key="hevy.workout_events",
                source_watermark_at=datetime(2026, 1, 1, tzinfo=UTC),
                overlap_seconds=300,
            )
        )
    sync.deps.hevy.workouts.get_workout_events.return_value = SimpleNamespace(
        page_count=1,
        events=[DeletedWorkout(type="deleted", id="w1", deleted_at="2026-01-02T00:00:00Z")],
    )
    assert sync.run()["ok"]
    assert store.query_one(HevyAppWorkout, id="w1") is None
    assert store.query_one(Workout, true_coach_id=123) is not None
    assert tc.workouts.inspect.return_value.workouts[0].state == "completed"
    assert sync.progress.pending() == []


def test_overlapping_delete_after_update_does_not_reimport_missing_workout(store, tmp_path):
    from types import SimpleNamespace

    from fitness_tracker.apis.hevy_app.types import DeletedWorkout, UpdatedWorkout
    from fitness_tracker.database.models.hevy_app import HevyAppWorkout
    from fitness_tracker.database.models.sync import HevyWorkoutSyncState, SyncCheckpoint

    sync, _tc, _ = setup_sync(store, tmp_path)
    assert sync.run("w1")["ok"]
    source = sync.deps.hevy.workouts.get_workout.return_value
    with store.unit_of_work() as tx:
        tx.orm.add(
            SyncCheckpoint(
                key="hevy.workout_events",
                source_watermark_at=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
                overlap_seconds=300,
            )
        )
    sync.deps.hevy.workouts.get_workout_events.return_value = SimpleNamespace(
        page_count=1,
        events=[
            UpdatedWorkout(type="updated", workout=source),
            DeletedWorkout(type="deleted", id="w1", deleted_at="2026-01-01T01:01:00Z"),
        ],
    )
    sync.deps.hevy.workouts.get_workout.return_value = None

    result = sync.run()

    checkpoint = store.query_one(SyncCheckpoint, key="hevy.workout_events")
    state = store.query_one(HevyWorkoutSyncState, workout_id="w1")
    assert result["discovery_error"] is None, result
    assert store.query_one(HevyAppWorkout, id="w1") is None
    assert state.status == "complete"
    assert state.stage == "deleted"
    assert sync.progress.pending() == []
    assert checkpoint.source_watermark_at.replace(tzinfo=UTC) == datetime.fromisoformat(
        "2026-01-01T01:01:00+00:00"
    )
