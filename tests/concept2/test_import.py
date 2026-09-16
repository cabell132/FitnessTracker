"""Concept2 source imports preserve detail without duplicating canonical work."""

from unittest.mock import Mock
import pytest

from fitness_tracker.apis.concept2 import Concept2APIError, ResultDocument
from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.database.models.tracker import Workout
from fitness_tracker.sync.concept2_tracker import Concept2SyncService


def result_payload():
    return {
        "id": 123,
        "user_id": 42,
        "type": "skierg",
        "date": "2026-09-10 08:19:00",
        "date_utc": "2026-09-10 07:19:00",
        "timezone": "Europe/London",
        "time": 977,
        "distance": 400,
        "workout_type": "FixedDistanceSplits",
        "drag_factor": 154,
        "metadata": {"data": {"serial_number": "monitor-123", "pm_version": 5}},
        "workout": {"splits": [{"time": 247, "distance": 100}]},
        "future_field": {"keep": True},
    }


def test_repeat_import_preserves_native_precision_and_does_not_create_workouts(store):
    document = ResultDocument.parse(result_payload(), {"data": [{"t": 7, "d": 20}]})
    with store.unit_of_work() as tx:
        assert tx.concept2.upsert(document) == "imported"
    with store.unit_of_work() as tx:
        assert tx.concept2.upsert(document) == "unchanged"
    result = store.query_one(Concept2Result, source_result_id=123)
    assert result.duration_tenths == 977
    assert result.raw_result["future_field"] == {"keep": True}
    assert result.raw_strokes == {"data": [{"t": 7, "d": 20}]}
    assert len(store.query_all(Concept2ResultSet)) == 1
    assert store.query_all(Workout) == []


def test_intervals_normalize_work_and_keep_rest_separate(store, payload):
    payload.update(
        workout_type="VariableInterval",
        workout={
            "intervals": [
                {"distance": 200, "time": 490, "rest_time": 600},
                {"distance": 200, "time": 487, "rest_time": 0},
            ]
        },
    )
    with store.unit_of_work() as tx:
        tx.concept2.upsert(ResultDocument.parse(payload))
    sets = sorted(store.query_all(Concept2ResultSet), key=lambda row: row.position)
    assert [(row.duration_tenths, row.rest_duration_tenths) for row in sets] == [
        (490, 600),
        (487, 0),
    ]


def test_source_update_and_later_strokes_refresh_without_duplicates(store, payload):
    with store.unit_of_work() as tx:
        tx.concept2.upsert(ResultDocument.parse(payload))
    payload["time"] = 976
    with store.unit_of_work() as tx:
        assert tx.concept2.upsert(ResultDocument.parse(payload, {"data": []})) == "updated"
    assert len(store.query_all(Concept2ResultSet)) == 1
    assert store.query_one(Concept2ResultSet, position=0).duration_tenths == 976
    assert store.query_one(Concept2Result, source_result_id=123).stroke_fetch_state == "available"


def test_unknown_structure_imports_raw_evidence_without_inventing_sets(store, payload):
    payload["workout_type"] = "FutureWorkout"
    payload["date_utc"] = None
    payload["timezone"] = None
    payload["metadata"] = None
    payload["workout"] = None
    with store.unit_of_work() as tx:
        tx.concept2.upsert(ResultDocument.parse(payload))
    assert store.query_one(Concept2Result, source_result_id=123).ended_at_utc is None
    assert store.query_all(Concept2ResultSet) == []


def test_failure_fetching_a_later_page_does_not_commit_partial_import(store):
    client = Mock()
    client.results.side_effect = RuntimeError("page failed")
    with pytest.raises(RuntimeError, match="page failed"):
        Concept2SyncService(store, client).sync()
    assert store.query_all(Concept2Result) == []


def test_reconciliation_reports_missing_evidence_without_deleting_it(store, payload):
    with store.unit_of_work() as tx:
        tx.concept2.upsert(ResultDocument.parse(payload))
    client = Mock()
    client.get_result.side_effect = Concept2APIError("Missing", "https://log.concept2.com", 404)
    report = Concept2SyncService(store, client).reconcile()
    assert report == {"available": [], "missing_or_inaccessible": [123]}
    assert len(store.query_all(Concept2Result)) == 1


def test_reconciliation_auth_failure_is_not_a_deletion(store, payload):
    with store.unit_of_work() as tx:
        tx.concept2.upsert(ResultDocument.parse(payload))
    client = Mock()
    client.get_result.side_effect = Concept2APIError("No access", "https://log.concept2.com", 401)
    with pytest.raises(Concept2APIError):
        Concept2SyncService(store, client).reconcile()
    assert len(store.query_all(Concept2Result)) == 1
