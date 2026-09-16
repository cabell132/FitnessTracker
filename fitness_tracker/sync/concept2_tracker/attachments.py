"""Build content-addressed Concept2 pace attachments for reviewed performed items."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from sqlalchemy.orm import Session
from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.database.models.tracker import Sets, WorkoutItem
from fitness_tracker.sync.concept2_tracker.graphs import generate_pace_graph
from fitness_tracker.sync.concept2_tracker.bike_graph import generate_bike_review


def pace_attachments(session: Session, plan: dict[str, Any], directory: Path) -> dict[str, Any]:
    """Generate available pace graphs; unsupported or missing samples become omissions.

    Args:
        session (Session): Database session holding authoritative links.
        plan (dict[str, Any]): Performed-item and target review plan.
        directory (Path): Workout artifact directory.

    Returns:
        dict[str, Any]: Result of the operation.
    """
    graphs, skipped = [], []
    directory.mkdir(parents=True, exist_ok=True)
    for item in plan["items"]:
        rows = (
            session.query(Concept2Result, Concept2ResultSet, Sets)
            .join(Concept2ResultSet, Concept2ResultSet.result_id == Concept2Result.id)
            .join(Sets, Sets.id == Concept2ResultSet.tracker_set_id)
            .join(WorkoutItem, WorkoutItem.id == Sets.workout_item_id)
            .filter(
                WorkoutItem.hevy_app_id == item["hevy_workout_item_id"],
                Concept2ResultSet.measurements_authoritative.is_(True),
            )
            .all()
        )
        seen = set()
        for result, _source, target in rows:
            if result.id in seen:
                continue
            seen.add(result.id)
            identity = {
                "hevy_workout_item_id": item["hevy_workout_item_id"],
                "set_index": target.index,
                "kind": "concept2_pace",
                "concept2_result_id": result.source_result_id,
            }
            try:
                content = _render(result, directory)
                digest = sha256(content).hexdigest()
                file = (
                    directory
                    / f"fitness-tracker-pace-{item['hevy_workout_item_id']}-{result.source_result_id}-{digest}.png"
                )
                if not file.exists():
                    file.write_bytes(content)
                graphs.append(
                    {
                        **identity,
                        "title": f"{item['name']} — Concept2 pace",
                        "file": file.name,
                        "sha256": digest,
                    }
                )
            except ValueError as error:
                skipped.append({**identity, "reason": str(error)})
    return {"graphs": graphs, "skipped": skipped}


def _render(result: Concept2Result, directory: Path) -> bytes:
    document = ResultDocument.parse(result.raw_result, result.raw_strokes)
    with TemporaryDirectory(dir=directory) as temp:
        output = Path(temp) / "pace.png"
        if result.machine_type == "bike":
            generate_bike_review(document, output)
        else:
            generate_pace_graph([document], output)
        content = output.read_bytes()
    return content
