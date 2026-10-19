"""Public decision builder for Hevy to True Coach Result review."""

from __future__ import annotations
from typing import Any
from fitness_tracker.sync_review.hevy.models import HevyToTrueCoachResultApplyError
from fitness_tracker.sync_review.hevy.mappings import _item_mappings
from fitness_tracker.sync_review.hevy.validation import (
    DecisionValidationState,
    PARTIAL_APPLY_BLOCKER_PREFIXES,
    _decisions_template,
    _decision_validation,
    _validate_apply_request,
)
from fitness_tracker.sync_review.hevy.requests import (
    _build_true_coach_update_request,
    _apply_report,
    _completion_status,
    _hevy_item_ids_by_target_id,
)


class HevyToTrueCoachResultDecisionBuilder:
    """Build and validate review decisions and True Coach update requests."""

    def decisions_template(
        self,
        hevy_workout_id: str,
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Create the editable result decisions template for a review plan.

        Args:
            hevy_workout_id (str): Hevy Workout id for the decisions file.
            items (list[dict[str, Any]]): Planned performed Hevy items.

        Returns:
            dict[str, Any]: JSON-serializable editable decisions template.
        """
        return _decisions_template(hevy_workout_id, items)

    def decision_validation(
        self,
        plan: dict[str, Any],
        decisions: dict[str, Any],
    ) -> dict[str, list[str]]:
        """Validate editable result decisions against a review plan.

        Args:
            plan (dict[str, Any]): Result sync review plan.
            decisions (dict[str, Any]): Editable Agent decisions.

        Returns:
            dict[str, list[str]]: Validation blockers and warnings.
        """
        return _decision_validation(plan, decisions)

    def validate_apply_request(
        self,
        validation: dict[str, Any],
        decisions: dict[str, Any],
    ) -> None:
        """Raise when decisions cannot be safely converted into an apply request.

        Args:
            validation (dict[str, Any]): Decision validation payload.
            decisions (dict[str, Any]): Editable Agent decisions.
        """
        _validate_apply_request(validation, decisions)

    def build_true_coach_update_request(
        self,
        plan: dict[str, Any],
        decisions: dict[str, Any],
    ) -> dict[str, Any]:
        """Build the exact True Coach update request payload for reviewed decisions.

        Args:
            plan (dict[str, Any]): Result sync review plan.
            decisions (dict[str, Any]): Editable Agent decisions.

        Returns:
            dict[str, Any]: JSON-serializable True Coach update request.
        """
        return _build_true_coach_update_request(plan, decisions)

    def apply_report(
        self,
        plan: dict[str, Any],
        decisions: dict[str, Any],
        request: dict[str, Any],
    ) -> dict[str, Any]:
        """Calculate item and completion reporting for an apply request.

        Args:
            plan (dict[str, Any]): Result sync review plan.
            decisions (dict[str, Any]): Editable Agent decisions.
            request (dict[str, Any]): True Coach update request.

        Returns:
            dict[str, Any]: Apply report fields for the request artifact.
        """
        return _apply_report(plan, decisions, request)

    def completion_status(
        self,
        *,
        approve_completion: bool,
        unresolved_hevy_workout_item_ids: list[int],
        completion_allowed: bool,
    ) -> str:
        """Calculate the completion outcome for a dry run or real apply.

        Args:
            approve_completion (bool): Whether decisions requested completion.
            unresolved_hevy_workout_item_ids (list[int]): Unresolved Hevy item ids.
            completion_allowed (bool): Whether completion is safe after apply.

        Returns:
            str: Completion status for the request artifact.
        """
        return _completion_status(
            approve_completion=approve_completion,
            unresolved_hevy_workout_item_ids=unresolved_hevy_workout_item_ids,
            completion_allowed=completion_allowed,
        )

    def hevy_item_ids_by_target_id(
        self,
        plan: dict[str, Any],
        decisions: dict[str, Any],
    ) -> dict[int, list[int]]:
        """Map effective True Coach target ids back to performed Hevy item ids.

        Args:
            plan (dict[str, Any]): Result sync review plan.
            decisions (dict[str, Any]): Editable Agent decisions.

        Returns:
            dict[int, list[int]]: Effective True Coach item ids mapped to Hevy item ids.
        """
        return _hevy_item_ids_by_target_id(plan, decisions)

    def item_mappings(
        self, item: dict[str, Any], decision: dict[str, Any]
    ) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """Return reviewed cardio Set partitions and their target decisions.

        Args:
            item (dict[str, Any]): Performed item with formatted Set results.
            decision (dict[str, Any]): Whole-item or partitioned mapping decision.

        Returns:
            list[tuple[dict[str, Any], dict[str, Any]]]: Items and effective decisions.
        """
        return _item_mappings(item, decision)


__all__ = [
    "PARTIAL_APPLY_BLOCKER_PREFIXES",
    "DecisionValidationState",
    "HevyToTrueCoachResultApplyError",
    "HevyToTrueCoachResultDecisionBuilder",
]
