from fitness_tracker.sync_review.hevy_to_true_coach_result_decisions import (
    HevyToTrueCoachResultDecisionBuilder,
)


def test_original_routine_ambiguity_requires_explicit_comment_decision(tmp_path):
    import json
    from fitness_tracker.apis.hevy_app.web.models import WebWorkout
    from fitness_tracker.sync_review.result_notes import add_prescription_notes
    from tests.unit.apis.hevy_app.test_workout_metadata import rich_workout

    rich = WebWorkout.model_validate(rich_workout()).model_copy(update={"routine_id": "routine"})
    item = {
        "hevy_workout_item_id": 1,
        "index": 0,
        "warnings": [],
        "blockers": [],
        "target": None,
        "candidates": [],
    }
    plan = {
        "workout": {"hevy_workout_id": "h", "true_coach_workout_id": 3},
        "items": [item],
        "target_items": [],
        "warnings": [],
    }
    path = tmp_path / "sync-review" / "truecoach-to-hevy" / "3" / "hevy-response.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "routine": {
                    "id": "routine",
                    "exercises": [
                        {"exercise_template_id": "template", "notes": "slow"},
                        {"exercise_template_id": "template", "notes": "fast"},
                    ],
                }
            }
        )
    )
    add_prescription_notes(plan, tmp_path, rich)
    builder = HevyToTrueCoachResultDecisionBuilder()
    decisions = builder.decisions_template("h", [item])
    assert "athlete_notes" in str(builder.decision_validation(plan, decisions)["blockers"])
    decisions["items"][0]["athlete_notes"] = "Felt good"
    assert builder.decision_validation(plan, decisions)["blockers"] == []
