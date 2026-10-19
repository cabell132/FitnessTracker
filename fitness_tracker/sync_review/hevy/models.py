"""Artifact paths and outcomes owned by Hevy Result review."""

from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class HevyToTrueCoachResultApplyError(Exception):
    """Raised when reviewed Hevy results cannot be applied safely."""


class HevyToTrueCoachResultReviewError(Exception):
    """Raised when a Hevy to True Coach result review cannot be produced."""


@dataclass(frozen=True)
class HevyToTrueCoachResultReviewBundle:
    """Paths written for one Hevy to True Coach result sync review."""

    directory: Path
    report_path: Path
    plan_path: Path
    decisions_path: Path
    decision_validation_path: Path


@dataclass(frozen=True)
class HevyToTrueCoachResultApplyResult:
    """Paths, request body, and report data for a True Coach result apply."""

    review_bundle: HevyToTrueCoachResultReviewBundle
    request_path: Path
    request: dict[str, Any]
    action: str
    updated_true_coach_workout_item_ids: list[int] = field(default_factory=list)
    omitted_hevy_workout_item_ids: list[int] = field(default_factory=list)
    unresolved_hevy_workout_item_ids: list[int] = field(default_factory=list)
    completion_status: str = "skipped"


@dataclass(frozen=True)
class ResultReviewArtifacts:
    """Rendered artifacts for one Hevy to True Coach result sync review."""

    plan: dict[str, Any]
    decisions: dict[str, Any]
    validation: dict[str, Any]
    report: str
