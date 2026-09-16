"""Recover copied prescription notes from the original Routine creation evidence."""

import json
from pathlib import Path
from typing import Any
from fitness_tracker.apis.hevy_app.web.models import WebWorkout


def add_prescription_notes(plan: dict[str, Any], root: Path, rich: WebWorkout | None) -> None:
    """Attach known original instructions only when Routine and exercise identities agree.

    Args:
        plan (dict[str, Any]): Performed-item and target review plan.
        root (Path): Routine artifact root.
        rich (WebWorkout | None): Matching rich website evidence.
    """
    if rich is None or rich.routine_id is None:
        return
    target = plan["workout"].get("true_coach_workout_id")
    path = root / "sync-review" / "truecoach-to-hevy" / str(target) / "hevy-response.json"
    if not path.exists():
        return
    routine = json.loads(path.read_text()).get("routine", {})
    if routine.get("id") != rich.routine_id:
        return
    for item in plan["items"]:
        exercise = rich.exercises[item["index"]]
        matches = [
            e
            for e in routine.get("exercises", [])
            if e.get("exercise_template_id") == exercise.exercise_template_id
        ]
        notes = {str(e.get("notes") or "") for e in matches}
        if len(notes) == 1:
            item["prescription_note_lines"] = [line.strip() for line in notes.pop().splitlines()]
        elif len(notes) > 1:
            item["athlete_notes_review_required"] = True
            item["warnings"].append(
                "Original Routine has different prescriptions for this exercise; review athlete_notes"
            )
