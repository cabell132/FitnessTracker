from fitness_tracker.sync_review.true_coach_to_hevy import classify_plan_safety


def test_routine_plan_safety_classifies_apply_blockers_and_missing_source_markers() -> None:
    plan = {
        "workout": {"id": 60, "title": "Unsafe Plan", "due": None, "state": "pending"},
        "items": [
            {
                "name": "Placeholder Press",
                "selected_hevy_template": {
                    "id": "hevy-placeholder",
                    "name": "#####PLACEHOLDER#####",
                    "type": "reps_only",
                    "equipment": "bodyweight",
                },
                "proposed_sets": [{"type": "normal", "reps": 10}],
                "planned_blocks": [],
                "warnings": [],
                "blockers": [],
            },
            {
                "name": "Tempo Press",
                "selected_hevy_template": {
                    "id": "hevy-press",
                    "name": "Press",
                    "type": "reps_only",
                    "equipment": "bodyweight",
                },
                "proposed_sets": [],
                "planned_blocks": [],
                "warnings": [],
                "blockers": [],
            },
            {
                "name": "Seated Knee Extension",
                "info": "2 x 30s iso hold then tempo reps",
                "selected_hevy_template": {
                    "id": "hevy-knee-extension",
                    "name": "Seated Knee Extension",
                    "type": "reps_only",
                    "equipment": "machine",
                },
                "proposed_sets": [{"type": "normal", "duration_seconds": 30}],
                "planned_blocks": [],
                "warnings": [],
                "blockers": [],
            },
            {
                "name": "Circuit Ladder",
                "selected_hevy_template": None,
                "proposed_sets": [],
                "planned_blocks": [
                    {
                        "source_text": "Goblet Squat",
                        "selected_hevy_template": {
                            "id": "hevy-goblet-squat",
                            "name": "Goblet Squat",
                            "type": "reps_only",
                            "equipment": "dumbbell",
                        },
                        "proposed_sets": [{"type": "normal", "reps": 12}],
                        "notes_only": False,
                        "warnings": [],
                        "blockers": ["Circuit block requires Agent decision: ladder"],
                    }
                ],
                "warnings": [],
                "blockers": ["Circuit block requires Agent decision: ladder"],
            },
        ],
    }

    assert classify_plan_safety(plan) == {
        "auto_safe": False,
        "review_required_reasons": [
            "Circuit block requires Agent decision: ladder",
            "Unsplit required mixed-mode item: Seated Knee Extension",
            "Invalid set payload for Tempo Press: no sets",
            "Placeholder Hevy exercise mapping: Placeholder Press",
            "Missing Routine source marker: TrueCoachWorkoutId",
        ],
    }
