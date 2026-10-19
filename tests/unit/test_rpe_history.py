"""Coverage audit protects noisy labels, source identity and chronological boundaries."""

import pytest

from scripts.audit_rpe_history import prepare, summarize


def row(set_id, **changes):
    record = {
        "set_id": set_id,
        "item_id": set_id,
        "set_index": 0,
        "set_type": "normal",
        "weight": 20.0,
        "reps": 10,
        "rpe": 8.0,
        "duration_seconds": "0.000",
        "distance_meters": None,
        "workout_id": set_id,
        "performed_at": "2026-09-07 06:00:00",
        "equipment_id": 2,
        "equipment": "Dumbbells",
        "loading_type": "fixed_weight",
        "exercise_id": 462,
        "exercise": "Chest Supported Incline Dumbbell Row",
        "prescription_id": 100,
        "set_source_id": 1000 + set_id,
        "set_source_item_id": 400,
        "item_source_id": 400,
        "item_source_workout_id": "source-workout",
        "workout_source_id": "source-workout",
        "item_source_exercise_id": "row-exercise",
        "exercise_source_id": "row-exercise",
        "source_weight": 20.0,
        "source_reps": 10,
        "source_rpe": 8.0,
        "source_type": "normal",
    }
    record.update(changes)
    return record


def test_rpe_floor_is_lower_bound_and_fractional_ratings_are_preserved():
    frame = prepare(
        {
            "rows": [
                row(1, rpe=6.0, source_rpe=6.0),
                row(2, rpe=8.5, source_rpe=8.5),
                row(3, rpe=None, source_rpe=None),
            ]
        }
    )

    assert frame["capacity_lower_bound"].tolist() == [True, False, False]
    assert frame["point_candidate"].tolist() == [False, True, False]
    assert frame.loc[1, "rpe"] == 8.5
    result = summarize(frame)
    assert result["era_sets"] == 3
    assert result["rated_sets"] == 2
    assert result["fractional_ratings"] == 1


def test_unknown_setup_and_placeholder_identity_do_not_become_training_evidence():
    frame = prepare(
        {
            "rows": [
                row(1, equipment_id=None, equipment=None),
                row(2, exercise="#####PLACEHOLDER#####", exercise_source_id=None),
            ]
        }
    )

    result = summarize(frame)
    assert result["numeric_candidates"] == 0
    assert result["source_mismatches"] == 1
    assert result["source_value_mismatches"] == 0
    assert result["unassigned_equipment"] == 1


def test_duplicate_source_links_and_changed_values_are_excluded():
    frame = prepare(
        {
            "rows": [
                row(1, set_source_id=1000),
                row(2, set_source_id=1000),
                row(3, source_rpe=7.0),
            ]
        }
    )

    result = summarize(frame)
    assert result["duplicate_source_sets"] == 2
    assert result["source_value_mismatches"] == 1
    assert result["numeric_candidates"] == 0


def test_final_set_coverage_uses_unrated_rows_in_complete_blocks():
    frame = prepare(
        {
            "rows": [
                row(1, item_id=1, set_index=0),
                row(2, item_id=1, set_index=1, rpe=None, source_rpe=None),
            ]
        }
    )

    result = summarize(frame)
    assert result["rated_last_sets"] == 0
    assert result["era_last_sets"] == 1


def test_test_day_load_variation_cannot_supply_its_own_training_evidence():
    records = [row(i, performed_at=f"2026-09-{i + 6:02d} 06:00:00") for i in range(1, 4)]
    records.extend(
        [
            row(4, performed_at="2026-09-10 06:00:00", weight=22, source_weight=22),
            row(5, performed_at="2026-09-10 18:00:00", weight=22, source_weight=22),
            row(6, performed_at="2026-09-11 06:00:00", weight=22, source_weight=22),
        ]
    )

    result = summarize(prepare({"rows": records}))

    assert result["modelling_coverage"][0]["eligible_test_days"] == ["2026-09-11"]


def test_duplicate_tracker_rows_are_rejected():
    with pytest.raises(ValueError, match="Duplicate tracker Set IDs"):
        prepare({"rows": [row(1), row(1)]})
