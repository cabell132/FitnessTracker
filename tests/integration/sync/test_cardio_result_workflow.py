"""Graph review and remote apply use the same validated performed-set mapping."""

import json
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

import fitness_tracker.sync
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.database.models.hevy_app import (
    HevyAppExercise,
    HevyAppSets,
    HevyAppWorkout,
    HevyAppWorkoutItem,
)
from fitness_tracker.database.models.tracker import Workout
from fitness_tracker.database.models.true_coach import TrueCoachWorkout, TrueCoachWorkoutItem
from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder
from fitness_tracker.sync_review.hevy_to_true_coach_result import HevyToTrueCoachResultReviewService


@pytest.fixture
def service(tmp_path, store):
    start, end = datetime(2026, 9, 8, 6, tzinfo=UTC), datetime(2026, 9, 8, 7, tzinfo=UTC)
    with store.unit_of_work() as uow:
        for row in [
            HevyAppWorkout(id="hevy", title="Run", description="", start_time=start, end_time=end),
            HevyAppExercise(
                id="cycle",
                name="Cycle",
                type="distance_duration",
                equipment="machine",
                default=True,
            ),
            TrueCoachWorkout(
                id=100,
                title="Run",
                due=start,
                short_description="",
                state="pending",
                rest_day=False,
                created_at=start,
                updated_at=start,
            ),
        ]:
            uow.session.add(row)
        uow.session.flush()
        for row in [
            Workout(hevy_app_id="hevy", true_coach_id=100),
            HevyAppWorkoutItem(
                id=10,
                workout_id="hevy",
                index=0,
                name="Cycle",
                notes="",
                exercise_id="cycle",
                sets=[
                    HevyAppSets(index=0, type="normal", distance_meters=2000, duration_seconds=180)
                ],
            ),
            TrueCoachWorkoutItem(
                id=101,
                workout_id=100,
                name="Cycle",
                info="2km",
                comment="",
                is_circuit=False,
                state="pending",
                position=1,
            ),
        ]:
            uow.session.add(row)
    rich = WebWorkout.model_validate(
        {
            "id": "hevy",
            "name": "Run",
            "start_time": int(start.timestamp()),
            "end_time": int(end.timestamp()),
            "exercises": [
                {
                    "id": "block",
                    "exercise_template_id": "cycle",
                    "title": "Cycle",
                    "sets": [
                        {
                            "id": "effort",
                            "index": 0,
                            "indicator": "normal",
                            "duration_seconds": 180,
                            "distance_meters": 2000,
                            "completed_at": "2026-09-08T06:03:20Z",
                        }
                    ],
                }
            ],
        }
    )
    data = b"Date/Time,Heart Rate [Avg] (count/min),Heart Rate [Min] (count/min),Heart Rate [Max] (count/min)\n2026-09-08 07:01:00,120,110,130\n2026-09-08 07:02:00,140,125,160\n2026-09-08 07:03:00,130,120,150\n"
    return HevyToTrueCoachResultReviewService(
        store,
        tmp_path / "reports",
        workout_reader=lambda wid: rich,
        cardio_graphs=CardioGraphBuilder(lambda day: data),
    )


def decisions(tmp_path, *, omit=False):
    path = tmp_path / "decisions.json"
    path.write_text(
        json.dumps(
            {
                "hevy_workout_id": "hevy",
                "approve_completion": True,
                "items": [
                    {
                        "hevy_workout_item_id": 10,
                        "override_true_coach_workout_item_id": 101,
                        "action": "omit" if omit else "sync",
                        "omit_reason": "Accidental entry" if omit else None,
                    }
                ],
            }
        )
    )
    return path


def test_dry_run_previews_graph_and_apply_attaches_to_reviewed_target(service, tmp_path):
    path = decisions(tmp_path)
    dry = service.write_apply_request("hevy", path)
    (graph,) = dry.request["cardio_graphs"]
    assert graph["true_coach_workout_item_id"] == 101
    assert (dry.review_bundle.directory / graph["file"]).exists()
    assert "Heart" not in dry.request["update_workout_items"][0]["body"]["workout_item"]["result"]
    writer = Mock()
    writer.attach_graph.return_value = {"name": graph["file"]}
    result = service.apply("hevy", workout_item_writer=writer, decisions_path=path)
    writer.attach_graph.assert_called_once_with(101, dry.review_bundle.directory / graph["file"])
    assert result.request["cardio_graphs"][0]["attachment"] == {"name": graph["file"]}
    assert [c[0] for c in writer.method_calls] == [
        "update_workout_item",
        "attach_graph",
        "mark_workout_completed",
    ]
    # Local text no-op on retry must not skip graph recovery after a partial failure.
    writer.reset_mock()
    service.apply("hevy", workout_item_writer=writer, decisions_path=path)
    writer.update_workout_item.assert_not_called()
    writer.attach_graph.assert_called_once()


def test_omitted_item_never_gets_graph_upload_operation(service, tmp_path):
    result = service.write_apply_request("hevy", decisions(tmp_path, omit=True))
    assert result.request["cardio_graphs"] == []


def test_graph_failure_prevents_workout_completion(service, tmp_path):
    writer = Mock()
    writer.attach_graph.side_effect = RuntimeError("Upload failed")
    with pytest.raises(RuntimeError, match="Upload failed"):
        service.apply("hevy", workout_item_writer=writer, decisions_path=decisions(tmp_path))
    writer.mark_workout_completed.assert_not_called()
