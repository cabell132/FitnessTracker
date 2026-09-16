from fitness_tracker.sync_review.hevy_to_true_coach_result_decisions import (
    HevyToTrueCoachResultDecisionBuilder,
)


def test_result_includes_comments_but_not_copied_prescription_or_markers():
    builder = HevyToTrueCoachResultDecisionBuilder()
    target = {
        "true_coach_workout_item_id": 4,
        "workout_id": 3,
        "name": "Row",
        "info": "3 x 1000m",
        "is_circuit": False,
        "position": 1,
        "assessment_id": None,
        "exercise_id": 2,
    }
    item = {
        "hevy_workout_item_id": 1,
        "target": target,
        "notes": "3 x 1000m\nFelt strong today\nTrueCoachWorkoutId: 3",
        "proposed_result_text": "1000m in 4 min",
    }
    plan = {
        "workout": {"hevy_workout_id": "h", "true_coach_workout_id": 3},
        "items": [item],
        "target_items": [target],
    }
    decisions = builder.decisions_template("h", [item])
    request = builder.build_true_coach_update_request(plan, decisions)
    assert request["update_workout_items"][0]["body"]["workout_item"]["result"] == (
        "1000m in 4 min\nFelt strong today"
    )
