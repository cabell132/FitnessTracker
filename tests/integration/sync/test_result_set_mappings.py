"""A combined cardio item can populate separate prescriptions without reusing Sets."""

import json
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.database.models.tracker import Exercise, Sets, WorkoutItem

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
from fitness_tracker.sync_review.hevy_to_true_coach_result import (
    HevyToTrueCoachResultApplyError,
    HevyToTrueCoachResultReviewService,
)


@pytest.fixture
def split_review(store, tmp_path):
    start = datetime(2026, 9, 8, 6, tzinfo=UTC)
    end = datetime(2026, 9, 8, 7, tzinfo=UTC)
    sets = [
        {"index": 0, "type": "normal", "distance_meters": 2000, "duration_seconds": 220},
        {"index": 1, "type": "normal", "distance_meters": 15000, "duration_seconds": 1787},
    ]
    with store.unit_of_work() as uow:
        uow.orm.add_all(
            [
                HevyAppWorkout(
                    id="split", title="Cycle", description="", start_time=start, end_time=end
                ),
                HevyAppExercise(
                    id="cycle", name="Cycle", type="distance_duration", equipment="machine"
                ),
                TrueCoachWorkout(
                    id=100,
                    title="Cycle",
                    due=start,
                    short_description="",
                    state="pending",
                    rest_day=False,
                    created_at=start,
                    updated_at=start,
                ),
            ]
        )
        uow.session.flush()
        uow.orm.add_all(
            [
                Workout(hevy_app_id="split", true_coach_id=100),
                HevyAppWorkoutItem(
                    id=10,
                    workout_id="split",
                    index=0,
                    name="Cycle",
                    notes="",
                    exercise_id="cycle",
                    sets=[HevyAppSets(**s) for s in sets],
                ),
                *[
                    TrueCoachWorkoutItem(
                        id=i,
                        workout_id=100,
                        name="Cycle",
                        info=info,
                        comment="",
                        is_circuit=False,
                        state="pending",
                        position=i - 100,
                    )
                    for i, info in [(101, "2km sprint"), (102, "15km steady")]
                ],
            ]
        )
    rich = WebWorkout.model_validate(
        {
            "id": "split",
            "name": "Cycle",
            "start_time": int(start.timestamp()),
            "end_time": int(end.timestamp()),
            "exercises": [
                {
                    "id": "block",
                    "exercise_template_id": "cycle",
                    "title": "Cycle",
                    "sets": [
                        {
                            **s,
                            "id": str(i),
                            "indicator": "normal",
                            "rpe": 8.5,
                            "completed_at": finish,
                        }
                        for i, (s, finish) in enumerate(
                            zip(sets, ["2026-09-08T06:04:00Z", "2026-09-08T06:35:00Z"], strict=True)
                        )
                    ],
                }
            ],
        }
    )
    header = "Date/Time,Heart Rate [Avg] (count/min),Heart Rate [Min] (count/min),Heart Rate [Max] (count/min)\n"
    health = (
        header + "".join(f"2026-09-08 07:{m:02}:00,140,130,150\n" for m in range(60))
    ).encode()
    service = HevyToTrueCoachResultReviewService(
        store,
        tmp_path,
        workout_reader=lambda _: rich,
        cardio_graphs=CardioGraphBuilder(lambda _: health),
    )
    decisions = {
        "hevy_workout_id": "split",
        "approve_completion": True,
        "items": [
            {
                "hevy_workout_item_id": 10,
                "action": "sync",
                "athlete_notes": "",
                "set_mappings": [
                    {"set_indices": [0], "true_coach_workout_item_id": 101},
                    {"set_indices": [1], "true_coach_workout_item_id": 102},
                ],
            }
        ],
    }
    return service, decisions, tmp_path / "decisions.json"


def test_partitioned_results_and_graphs_apply_to_distinct_targets(split_review):
    service, decisions, path = split_review
    path.write_text(json.dumps(decisions))
    preview = service.write_apply_request("split", path)
    results = {
        u["body"]["workout_item"]["id"]: u["body"]["workout_item"]["result"]
        for u in preview.request["update_workout_items"]
    }
    assert "2000m" in results[101]
    assert "15000m" not in results[101]
    assert "15000m" in results[102]
    assert "2000m" not in results[102]
    assert "@4:00 · RPE 8.5" in results[101]
    assert "@35:00 · RPE 8.5" in results[102]
    assert all("@ = time into workout" in text for text in results.values())
    assert [
        (g["true_coach_workout_item_id"], g["set_indices"])
        for g in preview.request["cardio_graphs"]
    ] == [(101, [0]), (102, [1])]
    writer = Mock()
    writer.attach_graph.return_value = {"verified": True}
    result = service.apply("split", decisions_path=path, workout_item_writer=writer)
    assert result.unresolved_hevy_workout_item_ids == []
    assert [call.args[0] for call in writer.attach_graph.call_args_list] == [101, 102]
    writer.mark_workout_completed.assert_called_once_with(100)


@pytest.mark.parametrize(
    "mappings",
    [
        [{"set_indices": [0], "true_coach_workout_item_id": 101}],
        [{"set_indices": [0, 0, 1], "true_coach_workout_item_id": 101}],
        [
            {"set_indices": [0], "true_coach_workout_item_id": 101},
            {"set_indices": [0, 1], "true_coach_workout_item_id": 102},
        ],
        [{"set_indices": [0, 1, 2], "true_coach_workout_item_id": 101}],
        [{"set_indices": [0, 1], "true_coach_workout_item_id": 999}],
        [{"set_indices": [False, 1], "true_coach_workout_item_id": 101}],
    ],
)
def test_invalid_partition_prevents_all_remote_writes(split_review, mappings):
    service, decisions, path = split_review
    decisions["items"][0]["set_mappings"] = mappings
    path.write_text(json.dumps(decisions))
    writer = Mock()
    with pytest.raises(HevyToTrueCoachResultApplyError):
        service.apply("split", decisions_path=path, workout_item_writer=writer)
    assert writer.method_calls == []


def test_partition_attachment_failure_withholds_completion_and_retries(split_review):
    service, decisions, path = split_review
    path.write_text(json.dumps(decisions))
    writer = Mock()
    writer.attach_graph.side_effect = [{"verified": True}, RuntimeError("Upload failed")]
    with pytest.raises(RuntimeError, match="Upload failed"):
        service.apply("split", decisions_path=path, workout_item_writer=writer)
    writer.mark_workout_completed.assert_not_called()
    writer.reset_mock()
    writer.attach_graph.side_effect = None
    writer.attach_graph.return_value = {"verified": True}
    service.apply("split", decisions_path=path, workout_item_writer=writer)
    writer.update_workout_item.assert_not_called()
    assert [call.args[0] for call in writer.attach_graph.call_args_list] == [101, 102]
    writer.mark_workout_completed.assert_called_once_with(100)


@pytest.fixture
def concept2_split(split_review, store):

    service, decisions, path = split_review
    document = ResultDocument.parse(
        {
            "id": 123,
            "user_id": 1,
            "type": "bike",
            "date": "2026-09-08 07:35:00",
            "workout_type": "VariableInterval",
            "distance": 17000,
            "time": 20071,
            "workout": {
                "intervals": [
                    {"distance": 2000, "time": 2198, "rest_time": 100},
                    {"distance": 15000, "time": 17873, "rest_time": 0},
                ]
            },
        },
        {
            "data": [
                {"t": 10, "d": 100, "p": 550},
                {"t": 2198, "d": 20000, "p": 550},
                {"t": 10, "d": 100, "p": 600},
                {"t": 17873, "d": 150000, "p": 600},
            ]
        },
    )
    with store.unit_of_work() as uow:
        uow.concept2.upsert(document)
        workout = uow.session.query(Workout).filter_by(hevy_app_id="split").one()
        exercise = Exercise(name="BikeErg")
        uow.session.add(exercise)
        uow.session.flush()
        result = uow.session.query(Concept2Result).one()
        result.exercise_id = exercise.id
        item = WorkoutItem(
            workout_id=workout.id, hevy_app_id=10, position=0, exercise_id=exercise.id
        )
        uow.session.add(item)
        uow.session.flush()
        sources = uow.session.query(Concept2ResultSet).order_by(Concept2ResultSet.position).all()
        for source in sources:
            target = Sets(workout_item_id=item.id, index=source.position, type="normal")
            uow.session.add(target)
            uow.session.flush()
            source.tracker_set_id = target.id
            source.measurements_authoritative = True
    return service, decisions, path


def test_concept2_partitions_keep_exact_measurements_and_separate_comparisons(concept2_split):
    service, decisions, path = concept2_split
    path.write_text(json.dumps(decisions))
    preview = service.write_apply_request("split", path)
    results = [u["body"]["workout_item"]["result"] for u in preview.request["update_workout_items"]]
    assert "3 min 39.8 sec" in results[0]
    assert "29 min 47.3 sec" in results[1]
    graphs = preview.request["cardio_graphs"]
    assert [(g["kind"], g["true_coach_workout_item_id"], g["set_indices"]) for g in graphs] == [
        ("concept2_comparison", 101, [0]),
        ("concept2_comparison", 102, [1]),
    ]
    assert graphs[0]["file"] != graphs[1]["file"]
    assert all(g["concept2_result_ids"] == [123] for g in graphs)
    assert len(preview.request["graph_replacements"]) == 2
