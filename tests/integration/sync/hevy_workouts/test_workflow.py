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


def setup_sync(store, tmp_path, *, cardio=False):
    public, rich = _performed_evidence(cardio)
    with store.unit_of_work() as tx:
        tx.concept2.session.add(
            HevyAppExercise(
                id="template",
                name=public["exercises"][0]["title"],
                type="distance_duration" if cardio else "weight_reps",
                equipment="machine",
            )
        )
    response, tc_workout, tc_item = _prescription(public)
    hevy, tc = MagicMock(), MagicMock()
    hevy.workouts.get_workout.return_value = HevyWorkout.model_validate(public)
    tc.workouts.inspect.return_value = response
    tc.workouts.inspect_workout_item.side_effect = lambda item_id: next(
        item for item in response.workout_items if item.id == item_id
    )

    def update(_id, body):
        tc_item.result = body.result
        tc_item.state = body.state

    tc.workouts.update_workout_item.side_effect = update
    tc.workouts.mark_as_completed.side_effect = lambda _id: setattr(
        tc_workout, "state", "completed"
    )
    deps = SyncDeps(
        store,
        hevy,
        tc,
        MagicMock(),
        MagicMock(),
        MagicMock(),
        result_workout_reader=lambda _: WebWorkout.model_validate(rich),
    )
    deps.dbx.files_download.return_value = (None, MagicMock(content=b""))
    return HevyWorkoutSync(deps, tmp_path), tc, tc_workout


def _performed_evidence(cardio):
    public = _workout_payload("w1")
    public["title"] = "01 Jan 2026\nSession\n123"
    rich = rich_workout()
    rich["name"] = public["title"]
    public["exercises"][0]["title"] = "Rowing Machine" if cardio else "Exercise"
    rich["exercises"][0]["title"] = public["exercises"][0]["title"]
    if cardio:
        for row in [public["exercises"][0]["sets"][0], rich["exercises"][0]["sets"][0]]:
            row.update(reps=None, weight_kg=None, distance_meters=1000, duration_seconds=240)
    return public, rich


def _prescription(public):
    from tests.integration.sync.test_hevy_to_true_coach_result_review import (
        _true_coach_workout_payload,
    )

    tc_workout = _true_coach_workout_payload(123, [4])
    tc_item = WorkoutItem(
        id=4,
        workout_id=123,
        name=public["exercises"][0]["title"],
        info="1 x 10",
        result="",
        is_circuit=False,
        state="pending",
        linked=False,
        position=1,
        assessment_id=None,
        created_at="2026-01-01",
        exercise_id=None,
        request_video=False,
    )
    response = WorkoutResponse.model_construct(workouts=[tc_workout], workout_items=[tc_item])
    return response, tc_workout, tc_item


def test_concept2_failure_keeps_import_and_never_calls_truecoach(store, tmp_path):
    sync, tc, _ = setup_sync(store, tmp_path, cardio=True)
    result = sync.run("w1")
    assert result["workouts"][0]["status"] == "failed"
    assert store.query_one(Workout, hevy_app_id="w1") is not None
    assert store.query_one(Sets, index=0).distance_meters == 1000
    tc.workouts.inspect.assert_not_called()
    assert sync.progress.pending() == ["w1"]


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


def _recording_with_strokes():
    from fitness_tracker.apis.concept2 import ResultDocument

    return ResultDocument.parse(
        {
            "id": 1,
            "user_id": 2,
            "type": "rower",
            "workout_type": "FixedDistanceSplits",
            "date": "2026-01-01 00:30:00",
            "date_utc": "2026-01-01 00:30:00",
            "distance": 1001,
            "time": 2405,
        },
        {"data": [{"t": 10, "p": 0}, {"t": 20, "p": 1250}, {"t": 40, "p": 1200}]},
    )


def _native_corrections(sync):
    from fitness_tracker.apis.hevy_app.workouts import HevyAppWorkouts
    from tests.unit.apis.hevy_app.test_workout_metadata import Session

    web = Session(web=True)
    web.rich = sync.deps.result_workout_reader("w1").model_dump(mode="json") | {
        key: value for key, value in rich_workout().items() if key not in {"exercises", "name"}
    }
    web.rich["exercises"][0]["volume_doubling_enabled"] = False
    original = sync.deps.hevy.workouts.get_workout.return_value

    def public_read(_):
        data = original.model_dump()
        for public, rich in zip(data["exercises"], web.rich["exercises"], strict=True):
            public["notes"] = rich["notes"]
            public["sets"] = [{**row, "type": row["indicator"]} for row in rich["sets"]]
        return HevyWorkout.model_validate(data)

    sync.deps.result_workout_reader = lambda _: WebWorkout.model_validate(web.rich)
    sync.review._workout_reader = sync.deps.result_workout_reader
    sync.deps.hevy.workouts.get_workout.side_effect = public_read
    sync.deps.hevy.workouts.correct_sets.side_effect = HevyAppWorkouts(
        MagicMock(), web
    ).correct_sets
    return web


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
