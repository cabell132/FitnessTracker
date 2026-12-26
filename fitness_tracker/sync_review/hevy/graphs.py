"""Keep Result graph attachments aligned with reviewed cardio Set mappings."""

from __future__ import annotations
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from sqlalchemy.orm import Session
from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder
from fitness_tracker.sync_review.cardio_graphs._sources import reviewed_recordings
from fitness_tracker.sync_review.hevy.models import HevyToTrueCoachResultApplyError
from fitness_tracker.sync_review.hevy_to_true_coach_result_decisions import (
    HevyToTrueCoachResultDecisionBuilder,
)
from fitness_tracker.sync_review.workflow import review_bundle_dir

_DECISION_BUILDER = HevyToTrueCoachResultDecisionBuilder()


@dataclass
class ResultGraphReview:
    """Build graphs for a whole Workout, replacing partitioned item graphs."""

    _cardio_graphs: CardioGraphBuilder | None
    _output_root: Path
    _decision_builder: HevyToTrueCoachResultDecisionBuilder

    def add_graphs(self, session: Session, plan: dict[str, Any], decisions: dict[str, Any]) -> None:
        """Add whole-Workout and reviewed partition graphs to the plan.

        Args:
            session (Session): Local recorded cardio evidence snapshot.
            plan (dict[str, Any]): Result plan mutated with graph artifact metadata.
            decisions (dict[str, Any]): Validated or editable Set mapping decisions.
        """
        if self._cardio_graphs is None:
            return
        directory = review_bundle_dir(
            self._output_root, "hevy-to-truecoach-results", plan["workout"]["hevy_workout_id"]
        )
        recordings = reviewed_recordings(session, plan)
        plan["cardio_graphs"] = self._cardio_graphs.build_recordings(recordings, directory)
        for decision in decisions["items"]:
            if decision.get("set_mappings") is None:
                continue
            item = next(
                i
                for i in plan["items"]
                if i["hevy_workout_item_id"] == decision["hevy_workout_item_id"]
            )
            try:
                mappings = self._decision_builder.item_mappings(item, decision)
            except HevyToTrueCoachResultApplyError:
                continue  # Validation reports invalid partitions and blocks apply.
            for key in ("graphs", "skipped"):
                plan["cardio_graphs"][key] = [
                    g
                    for g in plan["cardio_graphs"][key]
                    if g["hevy_workout_item_id"] != item["hevy_workout_item_id"]
                    or g.get("kind") == "concept2_superset"
                ]
            for selected, mapping in mappings:
                indices = {s["index"] for s in selected["sets"]}
                subset = replace(
                    recordings,
                    plan={**plan, "items": [selected]},
                    efforts=[
                        e
                        for e in recordings.efforts
                        if e.item_id == item["hevy_workout_item_id"] and e.index in indices
                    ],
                    skipped=[
                        g
                        for g in recordings.skipped
                        if g["hevy_workout_item_id"] == item["hevy_workout_item_id"]
                        and g["set_index"] in indices
                    ],
                )
                graphs = self._cardio_graphs.build_recordings(subset, directory)
                for key in ("graphs", "skipped"):
                    plan["cardio_graphs"][key].extend(
                        {
                            **g,
                            "true_coach_workout_item_id": mapping[
                                "override_true_coach_workout_item_id"
                            ],
                            "set_indices": sorted(indices),
                        }
                        for g in graphs[key]
                    )


def _graph_replacements(
    plan: dict[str, Any], decisions: dict[str, Any], graphs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    mappings = _DECISION_BUILDER.hevy_item_ids_by_target_id(plan, decisions)
    # A chart drawn without heart rate is still complete; only missing charts keep old ones.
    skipped = {
        source
        for item in plan["cardio_graphs"]["skipped"]
        if item.get("omitted") != "heart_rate"
        for source in item.get("source_hevy_workout_item_ids", [item["hevy_workout_item_id"]])
    }
    targets = {
        g["true_coach_workout_item_id"] for g in graphs if g.get("kind") == "concept2_comparison"
    }
    replacements = []
    for target in sorted(targets):
        selected = [g for g in graphs if g["true_coach_workout_item_id"] == target]
        # Items can share a target, so include those whose own chart is missing.
        sources = set(mappings[target]) | {
            source
            for g in selected
            for source in g.get("source_hevy_workout_item_ids", [g["hevy_workout_item_id"]])
        }
        if not sources & skipped:
            replacements.append(
                {"true_coach_workout_item_id": target, "files": [g["file"] for g in selected]}
            )
    return replacements


def _graph_operations(
    plan: dict[str, Any],
    decisions: dict[str, Any],
    request: dict[str, Any],
) -> list[dict[str, Any]]:
    mappings = _DECISION_BUILDER.hevy_item_ids_by_target_id(plan, decisions)
    applied_targets = {u["body"]["workout_item"]["id"] for u in request["update_workout_items"]}
    omitted = {i["hevy_workout_item_id"] for i in decisions["items"] if i.get("action") == "omit"}
    included = {
        source
        for target, sources in mappings.items()
        if target in applied_targets
        for source in sources
    } - omitted
    return [
        {**graph, "true_coach_workout_item_id": target}
        for graph in plan["cardio_graphs"]["graphs"]
        for target, sources in mappings.items()
        if target in applied_targets
        and graph["hevy_workout_item_id"] in sources
        and graph.get("true_coach_workout_item_id", target) == target
        and (
            graph.get("kind") != "concept2_superset"
            or target
            == next(t for t, ids in mappings.items() if graph["hevy_workout_item_id"] in ids)
        )
        and graph["hevy_workout_item_id"] not in omitted
        and set(graph.get("source_hevy_workout_item_ids", [])).issubset(included)
    ]
