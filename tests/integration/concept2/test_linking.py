"""Explicit equipment and Set links preserve canonical training evidence."""

import pytest
from pydantic import ValidationError
from fitness_tracker.apis.hevy_app.types.workout_requests import PostWorkoutsRequestSet
from fitness_tracker.sync.concept2_tracker import Concept2SyncService

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.database.models.concept2 import (
    Concept2Monitor,
    Concept2Result,
    Concept2ResultSet,
)
from fitness_tracker.database.models.tracker import Sets, Workout, WorkoutItem
from fitness_tracker.database.uow.concept2 import Concept2ReviewRequiredError
from fitness_tracker.sync.concept2_tracker.linking import (
    Concept2LinkService,
    EquipmentRegistration,
    ResultMapping,
)


def mapped_result(store, payload):
    with store.unit_of_work() as tx:
        tx.concept2.upsert(ResultDocument.parse(payload))
    service = Concept2LinkService(store)
    ids = service.register_equipment(EquipmentRegistration("SkiErg", "Gym SkiErg", "skierg"))
    result = store.query_one(Concept2Result, source_result_id=payload["id"])
    service.map_result(ResultMapping(result.id, **ids))
    return service, store.query_one(Concept2ResultSet, result_id=result.id)


def test_three_results_become_one_item_with_exact_durations(store, payload):
    source_ids = []
    for result_id, distance, duration in ((123, 400, 977), (124, 300, 762), (125, 200, 495)):
        payload.update(id=result_id, distance=distance, time=duration)
        service, source = mapped_result(store, payload)
        source_ids.append(source.id)
    workout_id = service.create_workout(source_ids, "SkiErg session")
    with store.unit_of_work() as tx:
        workout = tx.concept2.session.get(Workout, workout_id)
        assert len(workout.workout_items) == 1
        item = workout.workout_items[0]
        assert item.exercise.name == "SkiErg"
        assert item.equipment.name == "Gym SkiErg"
        assert [row.duration_seconds for row in sorted(item.sets, key=lambda row: row.index)] == [
            97.7,
            76.2,
            49.5,
        ]
        assert workout.start_date is None
    assert (
        store.query_one(Concept2Monitor, serial_number="monitor-123").equipment_id
        == item.equipment_id
    )
    with pytest.raises(Concept2ReviewRequiredError, match="already linked"):
        service.create_workout(source_ids, "Duplicate")
    assert len(store.query_all(Workout)) == 1


def test_link_does_not_replace_existing_canonical_measurement(store, payload):
    service, source = mapped_result(store, payload)
    service.create_workout([source.id], "First")
    source = store.query_one(Concept2ResultSet, id=source.id)
    with store.unit_of_work() as tx:
        target = tx.concept2.session.get(Sets, source.tracker_set_id)
        target.duration_seconds = 98
    service.link_set(source.id, source.tracker_set_id)
    assert store.query_one(Sets, id=source.tracker_set_id).duration_seconds == 98


def test_changed_linked_effort_requires_review_and_preserves_evidence(store, payload):
    service, source = mapped_result(store, payload)
    service.create_workout([source.id], "First")
    payload["time"] = 900
    with pytest.raises(Concept2ReviewRequiredError, match="changed"), store.unit_of_work() as tx:
        tx.concept2.upsert(ResultDocument.parse(payload))
    assert store.query_one(Concept2Result, source_result_id=123).duration_tenths == 977
    assert store.query_one(Concept2ResultSet, id=source.id).tracker_set_id is not None


def test_wrong_machine_equipment_mapping_is_rejected(store, payload):
    service, source = mapped_result(store, payload)
    ids = service.register_equipment(EquipmentRegistration("BikeErg", "Gym Bike", "bike"))
    with pytest.raises(Concept2ReviewRequiredError, match="must match"):
        service.map_result(ResultMapping(source.result_id, **ids))


def test_remapping_monitor_does_not_rewrite_history(store, payload):
    service, source = mapped_result(store, payload)
    ids = service.register_equipment(EquipmentRegistration("SkiErg", "Other SkiErg", "skierg"))
    before = store.query_one(Concept2Result, id=source.result_id).equipment_id
    with pytest.raises(Concept2ReviewRequiredError, match="Monitor already"):
        service.map_result(ResultMapping(source.result_id, **ids))
    assert store.query_one(Concept2Result, id=source.result_id).equipment_id == before


def test_populate_existing_empty_item_preserves_workout_and_prescription_rest(store, payload):
    service, source = mapped_result(store, payload)
    result = store.query_one(Concept2Result, id=source.result_id)
    with store.unit_of_work() as tx:
        workout = Workout(title="Push")
        tx.add(workout)
        tx.concept2.session.flush()
        item = WorkoutItem(
            workout_id=workout.id, position=4, exercise_id=result.exercise_id, rest=90
        )
        tx.add(item)
        tx.concept2.session.flush()
        item_id = item.id
    service.populate_item([source.id], item_id)
    assert len(store.query_all(Workout)) == 1
    assert store.query_one(WorkoutItem, id=item_id).rest == 90
    assert store.query_one(WorkoutItem, id=item_id).equipment_id == result.equipment_id
    assert store.query_one(Sets, workout_item_id=item_id).duration_seconds == 97.7
    with pytest.raises(Concept2ReviewRequiredError):
        service.populate_item([source.id], item_id)
    assert len(store.query_all(Sets)) == 1


def test_failure_after_an_earlier_import_rolls_back_the_whole_batch(store, payload):
    service, source = mapped_result(store, payload)
    service.create_workout([source.id], "First")
    documents = [
        ResultDocument.parse(dict(payload, id=124)),
        ResultDocument.parse(dict(payload, time=900)),
    ]
    with pytest.raises(Concept2ReviewRequiredError):
        Concept2SyncService(store).import_documents(documents)
    assert store.query_one(Concept2Result, source_result_id=124) is None


def test_fractional_tracker_duration_is_rejected_by_integer_only_hevy_payload(store, payload):
    service, source = mapped_result(store, payload)
    service.create_workout([source.id], "First")
    target = store.query_one(Sets, index=0)
    with pytest.raises(ValidationError):
        PostWorkoutsRequestSet(type="normal", duration_seconds=target.duration_seconds)


def test_unlinked_but_mapped_machine_change_requires_review(store, payload):
    mapped_result(store, payload)
    payload["metadata"]["data"]["serial_number"] = "different-monitor"
    with (
        pytest.raises(Concept2ReviewRequiredError, match="identity changed"),
        store.unit_of_work() as tx,
    ):
        tx.concept2.upsert(ResultDocument.parse(payload))
    assert (
        store.query_one(Concept2Result, source_result_id=123).monitor_serial_number == "monitor-123"
    )


def test_replace_existing_measurements_preserves_other_fields_and_repeat_import(store, payload):
    service, source = mapped_result(store, payload)
    workout_id = service.create_workout([source.id], "Push")
    target = store.query_one(Sets, index=0)
    with store.unit_of_work() as tx:
        row = tx.concept2.session.get(Sets, target.id)
        row.duration_seconds = 97
        row.rpe = 8.5
    service.replace_item_measurements([source.id], target.workout_item_id)
    with store.unit_of_work() as tx:
        # Simulate the SQL refresh performed by the Hevy importer.
        tx.concept2.session.get(Sets, target.id).duration_seconds = 97
        tx.concept2.restore_authoritative_sets(None)
    row = store.query_one(Sets, id=target.id)
    assert row.duration_seconds == 97.7
    assert row.rpe == 8.5
    assert store.query_one(Concept2ResultSet, id=source.id).measurements_authoritative
    assert store.query_one(Workout, id=workout_id).title == "Push"


def test_replacing_uncorrected_interval_uses_recorded_time_not_coarse_hevy_time(store, payload):
    payload["workout_type"] = "FixedDistanceInterval"
    payload["workout"] = {
        "intervals": [{"type": "distance", "distance": 400, "time": 977, "rest_time": 0}]
    }
    service, source = mapped_result(store, payload)
    service.create_workout([source.id], "Intervals")
    target = store.query_one(Sets, index=0)
    with store.unit_of_work() as tx:
        tx.orm.get(Sets, target.id).duration_seconds = 97

    service.replace_item_measurements([source.id], target.workout_item_id)

    assert store.query_one(Sets, id=target.id).duration_seconds == 97.7
    assert store.query_one(Concept2ResultSet, id=source.id).duration_tenths == 977


def test_review_uses_exact_measurements_and_preserves_hevy_evidence(store, payload):
    from fitness_tracker.sync.concept2_tracker.review import apply_concept2_measurements

    service, source = mapped_result(store, payload)
    service.create_workout([source.id], "Push")
    target = store.query_one(Sets, index=0)
    service.replace_item_measurements([source.id], target.workout_item_id)
    item = {
        "hevy_workout_item_id": None,
        "formatter": "distance_duration",
        "sets": [{"index": 0, "distance_meters": 400, "duration_seconds": 97, "rpe": 8.5}],
        "proposed_result_text": "400m in 1 min 37 sec @4:02.5 min/km — @1:31:00 · RPE 8.5\n\n@ = time into workout when marked complete",
    }
    with store.unit_of_work() as tx:
        apply_concept2_measurements(tx.concept2.session, {"items": [item]})
    assert "400m in 1 min 37.7 sec @4:04.2 min/km —" in item["proposed_result_text"]
    assert "(Concept2)" not in item["proposed_result_text"]
    assert "@1:31:00 · RPE 8.5" in item["proposed_result_text"]
    assert item["sets"][0]["hevy_measurements"]["duration_seconds"] == 97
    assert item["sets"][0]["duration_seconds"] == 97.7
    assert item["sets"][0]["measurement_source"]["result_id"] == 123


def test_replacement_distance_mismatch_leaves_existing_measurements(store, payload):
    service, source = mapped_result(store, payload)
    service.create_workout([source.id], "Push")
    target = store.query_one(Sets, index=0)
    with store.unit_of_work() as tx:
        tx.concept2.session.get(Sets, target.id).distance_meters = 500
        tx.concept2.session.get(Sets, target.id).duration_seconds = 98
    with pytest.raises(Concept2ReviewRequiredError, match="distances differ"):
        service.replace_item_measurements([source.id], target.workout_item_id)
    assert store.query_one(Sets, id=target.id).duration_seconds == 98
    assert not store.query_one(Concept2ResultSet, id=source.id).measurements_authoritative
