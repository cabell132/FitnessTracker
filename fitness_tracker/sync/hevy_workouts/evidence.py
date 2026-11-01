"""Source-bound decisions, run evidence and durable sync artifacts."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any
import json

from pydantic import BaseModel, ConfigDict, Field
from fitness_tracker.apis.concept2.timing import StrokeTimingSelection
from fitness_tracker.apis.hevy_app.types import (
    Workout as HevyWorkout,
)
from fitness_tracker.apis.hevy_app.web.models import WebWorkout


class SyncDecisions(BaseModel):
    """Agent decisions bound to the exact source evidence shown in the review."""

    model_config = ConfigDict(extra="forbid")
    source_fingerprint: str
    prescription_fingerprint: str | None = None
    concept2: dict[str, str] = Field(default_factory=dict)
    concept2_timing: dict[str, StrokeTimingSelection | None] = Field(default_factory=dict)
    # Recording key -> Athlete confirmation that Hevy logging started late.
    concept2_early_start: dict[str, str] = Field(default_factory=dict)
    results: dict[str, Any] | None = None


class ReviewNeededError(ValueError):
    """A reviewed correspondence is required before further remote changes."""


def fingerprint(workout: WebWorkout) -> str:
    """Hash performed content, ignoring source timestamps that change on unrelated saves.

    Args:
        workout (WebWorkout): Rich performed Workout.

    Returns:
        str: Result of the operation.
    """
    data = workout.model_dump(mode="json", exclude={"updated_at", "created_at"})
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


@dataclass
class _WorkoutRun:
    workout_id: str
    directory: Path
    source: HevyWorkout
    rich: WebWorkout
    decisions: SyncDecisions
    evidence: dict[str, Any]


def write(path: Path, value: Any) -> None:
    """Atomically write evidence, preserving previous content by digest on change.

    Args:
        path (Path): Artifact destination.
        value (Any): Serializable evidence to preserve.
    """
    content = json.dumps(value, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text() != content:
        old = path.read_bytes()
        (path.parent / f"{path.stem}.{sha256(old).hexdigest()[:12]}{path.suffix}").write_bytes(old)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content)
    temporary.replace(path)


def summary(run: _WorkoutRun, plan: dict, validation: dict) -> None:
    """Gather the agent's next decisions in one compact review artifact.

    Args:
        run (_WorkoutRun): Evidence and decisions for this Workout attempt.
        plan (dict): Performed-item and target review plan.
        validation (dict): Validated decision blockers and warnings.
    """
    directory, evidence = run.directory, run.evidence
    lines = [
        "# Hevy Workout sync review",
        "",
        f"Database: {evidence.get('database')}",
        f"Blockers: {validation['blockers']}",
        f"Warnings: {validation['warnings']}",
        "",
        "Concept2 matches: concept2-matches.json",
        "Exercise mappings, result text and graphs: report.md",
        "Edit sync-decisions.json; rerun sync-hevy with --decisions.",
        "",
    ]
    lines.extend(f"- {item['name']}: {item.get('proposed_result_text')}" for item in plan["items"])
    (directory / "sync-report.md").write_text("\n".join(lines))
