"""Unified sync preserves reviewed Set partitions in its graph report."""

import json
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest


@pytest.fixture
def unified_split(store, tmp_path):
    from tests.integration.sync.hevy_workouts.test_workflow import setup_sync
    from fitness_tracker.sync.hevy_workouts.workflow import HevyWorkoutSync

    sync, tc, _ = setup_sync(store, tmp_path, cardio=True)
    public = sync.deps.hevy.workouts.get_workout.return_value
    rich = sync.deps.result_workout_reader("w1")
    public.exercises[0].sets.append(public.exercises[0].sets[0].model_copy(update={"index": 1}))
    rich.exercises[0].sets.append(
        rich.exercises[0]
        .sets[0]
        .model_copy(
            update={
                "index": 1,
                "id": "set-two",
                "completed_at": datetime(2026, 1, 1, 0, 40, tzinfo=UTC),
            }
        )
    )
    sync.deps.result_workout_reader = lambda _: rich
    response = tc.workouts.inspect.return_value
    response.workout_items.append(
        response.workout_items[0].model_copy(update={"id": 5, "position": 2})
    )

    def update(item_id, body):
        item = next(i for i in response.workout_items if i.id == item_id)
        item.result, item.state = body.result, body.state

    tc.workouts.update_workout_item.side_effect = update
    tc.attachments.attach_graph.return_value = {"name": "verified"}
    sync.deps.concept2 = Mock()
    sync.deps.concept2.results.return_value = []
    header = "Date/Time,Heart Rate [Avg] (count/min),Heart Rate [Min] (count/min),Heart Rate [Max] (count/min)\n"
    sync.deps.dbx.files_download.return_value[1].content = (
        header + "".join(f"2026-01-01 00:{m:02}:00,140,130,150\n" for m in range(60))
    ).encode()
    return HevyWorkoutSync(sync.deps, tmp_path)


def test_unified_sync_reports_the_reviewed_partition_graphs(unified_split):
    sync = unified_split
    assert sync.run("w1", review_only=True)["workouts"][0]["status"] == "review_required"
    path = sync.directory("w1") / "sync-decisions.json"
    decisions = json.loads(path.read_text())
    decisions["results"]["items"][0].update(
        {
            "override_true_coach_workout_item_id": None,
            "set_mappings": [
                {"set_indices": [0], "true_coach_workout_item_id": 4},
                {"set_indices": [1], "true_coach_workout_item_id": 5},
            ],
        }
    )
    path.write_text(json.dumps(decisions))
    result = sync.run("w1", decisions_path=path)
    assert result["ok"], result
    graphs = result["workouts"][0]["graphs"]["graphs"]
    assert [(g["true_coach_workout_item_id"], g["set_indices"]) for g in graphs] == [
        (4, [0]),
        (5, [1]),
    ]
