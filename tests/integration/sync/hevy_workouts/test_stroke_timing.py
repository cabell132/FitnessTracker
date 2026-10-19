"""Reviewed stroke estimates survive the complete sync, readback and retry path."""

from datetime import UTC
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import inspect

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.database.models.tracker import Sets, Workout
from fitness_tracker.database.uow.concept2 import Concept2ReviewRequiredError
from fitness_tracker.sync.concept2_tracker import Concept2SyncService
from fitness_tracker.sync.concept2_tracker.matching import recorded_efforts
from fitness_tracker.apis.concept2.timing import timing_fingerprint
from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder
from tests.integration.sync.hevy_workouts.test_workflow import setup_sync, _native_corrections


@pytest.fixture
def delayed_sync(store, tmp_path):
    data = json.loads(Path("tests/unit/sync/fixtures/rower-delayed-start.json").read_text())
    document = ResultDocument.parse(data["result"], data["strokes"])
    sync, tc, _ = setup_sync(store, tmp_path, cardio=True)
    web = _native_corrections(sync)
    original = web.rich["exercises"][0]["sets"][0]
    web.rich["exercises"][0]["sets"] = [
        original
        | {
            "index": recording.position,
            "id": str(100 + recording.position),
            "distance_meters": 500,
            "duration_seconds": round(recording.duration_seconds),
            "completed_at": recording.completed_at.isoformat(),
        }
        for recording in recorded_efforts(document)
    ]
    sync.deps.concept2 = MagicMock()
    sync.deps.concept2.results.return_value = [document]
    sync.review._cardio_graphs = CardioGraphBuilder(lambda _: None)
    tc.attachments.attach_graph.return_value = {"name": "verified-pace"}
    return sync, tc, web, document


def _review_choices(sync, document):
    outcome = sync.run("w1", review_only=True)
    assert outcome["workouts"][0]["status"] == "review_ready", outcome
    path = sync.directory("w1") / "sync-decisions.json"
    decisions = json.loads(path.read_text())
    decisions["concept2_timing"] = {
        f"42:{position}": {
            "reference_position": 0,
            "source_fingerprint": timing_fingerprint(document),
        }
        for position in (1, 2)
    }
    path.write_text(json.dumps(decisions))
    return path


def _saved_estimates(store):
    with store.unit_of_work() as tx:
        sources = tx.orm.query(Concept2ResultSet).order_by(Concept2ResultSet.position).all()
        return [source.duration_estimate for source in sources]


def test_result_set_schema_needs_no_duration_estimate_column(store):
    with store.unit_of_work() as tx:
        columns = {
            column["name"] for column in inspect(tx.orm.get_bind()).get_columns("Concept2ResultSet")
        }
    assert "duration_tenths" in columns
    assert "duration_estimate" not in columns


def test_review_offers_estimates_without_applying_them(store, delayed_sync):
    sync, _tc, web, document = delayed_sync
    _review_choices(sync, document)
    candidates = json.loads((sync.directory("w1") / "concept2-matches.json").read_text())
    assert candidates[1]["candidates"][1]["timing_estimate"]["duration_tenths"] == 1209
    assert not any(c["method"] == "PUT" for c in web.calls)
    assert _saved_estimates(store) == [None, None, None]


def test_reviewed_estimates_sync_with_provenance(store, delayed_sync):
    sync, _tc, web, document = delayed_sync
    original = json.dumps((document.raw_result, document.raw_strokes), sort_keys=True)
    finishes = [r.completed_at for r in recorded_efforts(document)]
    path = _review_choices(sync, document)
    outcome = sync.run("w1", decisions_path=path)
    assert outcome["workouts"][0]["status"] == "complete", outcome
    targets = sorted(store.query_all(Sets), key=lambda s: s.index)
    assert [s.duration_seconds for s in targets] == [120, 120.9, 121]
    assert [s.completed_at.replace(tzinfo=UTC) for s in targets] == finishes
    with store.unit_of_work() as tx:
        sources = tx.orm.query(Concept2ResultSet).order_by(Concept2ResultSet.position).all()
        assert [s.duration_tenths for s in sources] == [1200, 1463, 1401]
        assert [s.duration_estimate is not None for s in sources] == [False, True, True]
    assert [s["duration_seconds"] for s in web.rich["exercises"][0]["sets"]] == [120, 121, 121]
    assert "estimated from first stroke" in web.rich["exercises"][0]["notes"]
    result = store.query_one(Concept2Result, source_result_id=42)
    assert json.dumps((result.raw_result, result.raw_strokes), sort_keys=True) == original


def test_estimates_reach_results_and_graphs(delayed_sync):
    sync, tc, _web, document = delayed_sync
    path = _review_choices(sync, document)
    assert sync.run("w1", decisions_path=path)["workouts"][0]["status"] == "complete"
    result_text = tc.workouts.update_workout_item.call_args.args[1].result
    assert "2 min 0.9 sec" in result_text
    assert result_text.count("estimated from first stroke") == 2
    plan = json.loads((sync.directory("w1") / "plan.json").read_text())
    assert plan["items"][0]["sets"][1]["measurement_source"]["recorded_duration_seconds"] == 146.3
    assert plan["cardio_graphs"]["graphs"], plan.get("cardio_graphs")


def test_estimates_survive_repeat_sync_without_another_native_write(store, delayed_sync):
    sync, _tc, web, document = delayed_sync
    path = _review_choices(sync, document)
    assert sync.run("w1", decisions_path=path)["workouts"][0]["status"] == "complete"
    before = len([c for c in web.calls if c["method"] == "PUT"])
    outcome = sync.run("w1")
    assert outcome["workouts"][0]["status"] == "complete", outcome
    assert [s.duration_seconds for s in sorted(store.query_all(Sets), key=lambda s: s.index)] == [
        120,
        120.9,
        121,
    ]
    assert len([c for c in web.calls if c["method"] == "PUT"]) == before


def test_legacy_sql_refresh_preserves_estimated_canonical_duration(store, delayed_sync):
    sync, _tc, _web, document = delayed_sync
    path = _review_choices(sync, document)
    assert sync.run("w1", decisions_path=path)["workouts"][0]["status"] == "complete"

    with store.unit_of_work() as tx:
        true_coach_id = tx.orm.query(Workout).filter_by(hevy_app_id="w1").one().true_coach_id
        tx.cross_domain.update_hevy_tracker_sets(true_coach_id)
        tx.concept2.restore_authoritative_sets(true_coach_id)
        tx.orm.flush()
        targets = tx.orm.query(Sets).order_by(Sets.index).all()
        assert [target.duration_seconds for target in targets] == [120, 120.9, 121]
        sources = tx.orm.query(Concept2ResultSet).order_by(Concept2ResultSet.position).all()
        assert [source.effective_duration_tenths for source in sources] == [1200, 1209, 1210]


@pytest.mark.parametrize("scenario", [(21, 6, 2), (6, 6, 0)])
def test_nondefault_reference_survives_repeat_sync(
    store, delayed_sync, scenario: tuple[int, int, int]
):
    sync, _tc, web, document = delayed_sync
    first_t, third_t, expected_reference = scenario
    strokes = json.loads(json.dumps(document.raw_strokes))
    strokes["data"][0]["t"] = first_t
    strokes["data"][121]["t"] = third_t
    changed = ResultDocument.parse(document.raw_result, strokes)
    sync.deps.concept2.results.return_value = [changed]
    path = _review_choices(sync, changed)
    decisions = json.loads(path.read_text())
    decisions["concept2_timing"] = {
        "42:1": {"reference_position": 2, "source_fingerprint": timing_fingerprint(changed)},
        "42:2": None,
    }
    path.write_text(json.dumps(decisions))

    assert sync.run("w1", decisions_path=path)["workouts"][0]["status"] == "complete"
    native_writes = len([call for call in web.calls if call["method"] == "PUT"])
    assert sync.run("w1")["workouts"][0]["status"] == "complete"
    assert len([call for call in web.calls if call["method"] == "PUT"]) == native_writes
    estimates = _saved_estimates(store)
    assert estimates[1].reference_position == expected_reference
    assert estimates[1].duration_tenths == 1209


def test_detects_and_corrects_late_starts_automatically(store, delayed_sync):
    sync, _tc, web, _document = delayed_sync
    outcome = sync.run("w1")
    assert outcome["workouts"][0]["status"] == "complete", outcome
    native_writes = len([call for call in web.calls if call["method"] == "PUT"])
    assert sync.run("w1")["workouts"][0]["status"] == "complete"
    assert len([call for call in web.calls if call["method"] == "PUT"]) == native_writes
    assert [s.duration_seconds for s in sorted(store.query_all(Sets), key=lambda s: s.index)] == [
        120,
        120.9,
        121,
    ]
    assert [
        s.duration_tenths
        for s in sorted(store.query_all(Concept2ResultSet), key=lambda s: s.position)
    ] == [
        1200,
        1463,
        1401,
    ]


def test_null_overrides_keep_recorded_duration(store, delayed_sync):
    sync, _tc, _web, document = delayed_sync
    path = _review_choices(sync, document)
    decisions = json.loads(path.read_text())
    decisions["concept2_timing"] = {"42:1": None, "42:2": None}
    path.write_text(json.dumps(decisions))
    assert sync.run("w1", decisions_path=path)["workouts"][0]["status"] == "complete"
    assert [s.duration_seconds for s in sorted(store.query_all(Sets), key=lambda s: s.index)] == [
        120,
        146.3,
        140.1,
    ]
    assert _saved_estimates(store) == [None, None, None]


def test_missing_early_strokes_leave_recorded_durations_unchanged(store, delayed_sync):
    sync, _tc, _web, document = delayed_sync
    strokes = json.loads(json.dumps(document.raw_strokes))
    strokes["data"][60]["d"] = 60
    sync.deps.concept2.results.return_value = [ResultDocument.parse(document.raw_result, strokes)]
    assert sync.run("w1")["workouts"][0]["status"] == "complete"
    assert [s.duration_seconds for s in sorted(store.query_all(Sets), key=lambda s: s.index)] == [
        120,
        146.3,
        140.1,
    ]
    assert _saved_estimates(store) == [None, None, None]


def test_long_idle_matches_using_estimated_duration_and_survives_retry(store, delayed_sync):
    sync, _tc, web, document = delayed_sync
    raw = json.loads(json.dumps(document.raw_result))
    strokes = json.loads(json.dumps(document.raw_strokes))
    raw["workout"]["intervals"][1]["time"] += 1740
    raw["time"] += 1740
    for stroke in strokes["data"][60:121]:
        stroke["t"] += 1740
    longer = ResultDocument.parse(raw, strokes)
    sync.deps.concept2.results.return_value = [longer]
    for row, recording in zip(
        web.rich["exercises"][0]["sets"], recorded_efforts(longer), strict=True
    ):
        row["completed_at"] = recording.completed_at.isoformat()
    web.rich["exercises"][0]["sets"][1]["duration_seconds"] = 121
    first = sync.run("w1")
    assert first["workouts"][0]["status"] == "complete", first
    assert store.query_one(Sets, index=1).duration_seconds == 120.9
    assert sync.run("w1")["workouts"][0]["status"] == "complete"


def test_unknown_timing_selection_rolls_back_all_corrections(store, delayed_sync):
    sync, tc, web, document = delayed_sync
    path = _review_choices(sync, document)
    decisions = json.loads(path.read_text())
    decisions["concept2_timing"]["42:99"] = decisions["concept2_timing"]["42:1"]
    path.write_text(json.dumps(decisions))
    outcome = sync.run("w1", decisions_path=path)
    assert outcome["workouts"][0]["status"] != "complete"
    assert "selected Concept2 recordings" in outcome["workouts"][0]["error"]
    assert _saved_estimates(store) == [None, None, None]
    assert not any(c["method"] == "PUT" for c in web.calls)
    tc.workouts.update_workout_item.assert_not_called()


def test_changed_strokes_require_review_before_refreshing_an_estimate(store, delayed_sync):
    sync, _tc, _web, document = delayed_sync
    path = _review_choices(sync, document)
    assert sync.run("w1", decisions_path=path)["workouts"][0]["status"] == "complete"
    strokes = json.loads(json.dumps(document.raw_strokes))
    strokes["data"][60]["t"] += 1
    changed = ResultDocument.parse(document.raw_result, strokes)
    with pytest.raises(Concept2ReviewRequiredError, match="duration estimate"):
        Concept2SyncService(store).import_documents([changed])
    assert store.query_one(Concept2Result, source_result_id=42).raw_strokes == document.raw_strokes
