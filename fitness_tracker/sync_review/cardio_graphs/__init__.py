"""Build cardio graph review artifacts from validated Hevy sets and Apple Health."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from dataclasses import dataclass, field
from hashlib import sha256
from math import isfinite
from pathlib import Path
from typing import Any

import pandas as pd

from fitness_tracker.sync_review.cardio_graphs._health import read_health_day
from fitness_tracker.sync_review.cardio_graphs._health import (
    DropboxHealthExports as DropboxHealthExports,
)
from fitness_tracker.sync_review.cardio_graphs._plot import render_graph
from fitness_tracker.sync_review.cardio_graphs._charts import render_comparison, render_superset
from fitness_tracker.sync_review.cardio_graphs._recordings import (
    HeartRateTrace,
    RecordedEffort,
    RecordingReview,
    Superset,
    concept2_heart_rate,
)


@dataclass
class _BuildContext:
    workout: dict[str, Any]
    directory: Path
    days: dict[date, pd.DataFrame] = field(default_factory=dict)


class CardioGraphBuilder:
    """Keep heart-rate evidence and statistics on graphs, outside result text."""

    def __init__(self, read_day: Callable[[date], bytes | None]) -> None:
        """Accept a daily CSV reader; missing exports return None.

        Args:
            read_day (Callable[[date], bytes | None]): Apple Health export reader.
        """
        self._read_day = read_day

    def build(self, plan: dict[str, Any], directory: Path) -> dict[str, Any]:
        """Render one graph per timed distance Set, recording unavailable evidence.

        Args:
            plan (dict[str, Any]): Result plan with validated website metadata.
            directory (Path): Review artifact directory.

        Returns:
            dict[str, Any]: Graph paths, statistics and skipped-Set reasons.
        """
        context = _BuildContext(plan["workout"], directory)
        graphs, skipped = [], []
        for item in plan["items"]:
            if item["formatter"] != "distance_duration":
                continue
            for effort in item["sets"]:
                identity = {
                    "hevy_workout_item_id": item["hevy_workout_item_id"],
                    "set_index": effort["index"],
                }
                try:
                    graph = self._build_effort(item, effort, context)
                    graphs.append({**identity, **graph})
                except ValueError as exc:
                    skipped.append({**identity, "reason": str(exc)})
        return {"graphs": graphs, "skipped": skipped}

    def build_recordings(self, review: RecordingReview, directory: Path) -> dict[str, Any]:
        """Build machine comparisons and full supersets, suppressing per-Set HR charts.

        Args:
            review (RecordingReview): Linked recordings and complete performed plan.
            directory (Path): Content-addressed artifact directory.

        Returns:
            dict[str, Any]: Graphs and explicit omissions for the result review.
        """
        items = review.plan["items"]
        unlinked = [i for i in items if i["hevy_workout_item_id"] not in review.linked_item_ids]
        result = self.build({**review.plan, "items": unlinked}, directory)
        result["skipped"].extend(review.skipped)
        context = _BuildContext(review.plan["workout"], directory)
        for item in items:
            if item["hevy_workout_item_id"] in review.linked_item_ids:
                self._comparison(result, (item, review.efforts), context)
        groups = {
            i["superset_id"]
            for i in items
            if i.get("superset_id") is not None
            and i["hevy_workout_item_id"] in review.linked_item_ids
        }
        for group_id in sorted(groups):
            members = [i for i in items if i.get("superset_id") == group_id]
            if len(members) > 1:
                self._superset(result, (members, review.efforts), context)
        return result

    def _comparison(
        self,
        result: dict[str, Any],
        evidence: tuple[dict[str, Any], list[RecordedEffort]],
        context: _BuildContext,
    ) -> None:
        item, recordings = evidence
        identity = _identity([item], "concept2_comparison")
        try:
            efforts = _complete_efforts([item], recordings)
            heart_rates, omissions = self._comparison_heart_rates(efforts, context)
            result["skipped"].extend(_overlay_omissions(identity, omissions))
            graph = _save_graph(
                render_comparison(efforts, heart_rates), identity, context.directory
            )
            graph["concept2_result_ids"] = [e.document.result.id for e in efforts]
            if heart_rates is not None:
                graph["heart_rate"] = _save_comparison_heart_rates(
                    heart_rates, graph, context.directory
                )
            result["graphs"].append(graph)
        except ValueError as error:
            result["skipped"].append({**identity, "reason": str(error)})

    def _comparison_heart_rates(
        self, efforts: list[RecordedEffort], context: _BuildContext
    ) -> tuple[dict[int, HeartRateTrace], list[dict[str, Any]]]:
        samples, omissions = {}, []
        for effort in efforts:
            concept2 = concept2_heart_rate(effort)
            if concept2 is not None:
                samples[effort.index] = concept2
                continue
            if effort.interval is None:
                omissions.append(
                    {"set_index": effort.index, "reason": "Missing Set timing; heart rate omitted"}
                )
                continue
            try:
                start, end = effort.interval
                samples[effort.index] = HeartRateTrace(
                    self._samples(start, end, context.days), "apple_health", effort.index
                )
            except ValueError as error:
                omissions.append(
                    {"set_index": effort.index, "reason": f"Heart rate omitted: {error}"}
                )
        return samples, omissions

    def _superset(
        self,
        result: dict[str, Any],
        evidence: tuple[list[dict[str, Any]], list[RecordedEffort]],
        context: _BuildContext,
    ) -> None:
        members, recordings = evidence
        identity = _identity(members, "concept2_superset")
        try:
            group = Superset(_complete_efforts(members, recordings))
            traces, omissions = self._superset_heart_rates(group, context)
            result["skipped"].extend(_overlay_omissions(identity, omissions))
            content = render_superset(group, traces)
            graph = _save_graph(content, identity, context.directory)
            graph.update(
                start=group.start.isoformat(),
                end=group.end.isoformat(),
                work_seconds=sum(e.seconds for e in group.efforts),
                rest_seconds=sum((b - a).total_seconds() for a, b in group.gaps),
            )
            if traces:
                samples = pd.concat(
                    [trace.samples.assign(source=trace.source) for trace in traces]
                ).sort_index()
                graph["active_heart_rate"] = group.heart_rate_stats(samples)
                graph["heart_rate_sources"] = sorted({trace.source for trace in traces})
                samples.to_csv(
                    context.directory / graph["file"].replace(".png", ".csv"), index_label="time"
                )
            result["graphs"].append(graph)
        except ValueError as error:
            result["skipped"].append({**identity, "reason": str(error)})

    def _superset_heart_rates(
        self, group: Superset, context: _BuildContext
    ) -> tuple[list[HeartRateTrace], list[dict[str, Any]]]:
        concept2 = [concept2_heart_rate(effort) for effort in group.efforts]
        traces: list[HeartRateTrace] = []
        omissions: list[dict[str, Any]] = []
        if all(trace is None for trace in concept2):
            try:
                traces.append(
                    HeartRateTrace(
                        self._samples(group.start, group.end, context.days), "apple_health"
                    )
                )
            except ValueError as error:
                omissions.append({"reason": str(error)})
            return traces, omissions
        for effort, trace in zip(group.efforts, concept2, strict=True):
            if trace is not None:
                traces.append(trace)
                continue
            try:
                start, end = group.interval(effort)
                traces.append(
                    HeartRateTrace(
                        self._samples(start, end, context.days), "apple_health", effort.index
                    )
                )
            except ValueError as error:
                omissions.append(
                    {"set_index": effort.index, "reason": f"Heart rate omitted: {error}"}
                )
        return traces, omissions

    def _samples(
        self, start: pd.Timestamp, end: pd.Timestamp, days: dict[date, pd.DataFrame]
    ) -> pd.DataFrame:
        frames = []
        day, last = start.tz_convert("Europe/London").date(), end.tz_convert("Europe/London").date()
        while day <= last:
            if day not in days:
                days[day] = read_health_day(self._read_day(day))
            frames.append(days[day])
            day += timedelta(days=1)
        samples = pd.concat(frames).sort_index()
        samples = samples.loc[(samples.index >= start) & (samples.index <= end)]
        expected = pd.date_range(start.ceil("min"), end.floor("min"), freq="min")
        if len(samples) < 2 or not samples.index.equals(expected):
            msg = "Incomplete minute-level heart-rate coverage; graph omitted"
            raise ValueError(msg)
        return samples

    def _build_effort(
        self, item: dict[str, Any], effort: dict[str, Any], context: _BuildContext
    ) -> dict[str, Any]:
        start, end = _interval(context.workout, effort)
        samples = self._samples(start, end, context.days)
        directory = context.directory
        summary = {
            "title": f"{item['name']} — {effort['distance_meters']:g} m · Set {effort['index'] + 1}",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "mean_bpm": float(samples["mean"].mean()),
            "max_bpm": float(samples["max"].max()),
        }
        identity = f"{context.workout['hevy_workout_id']}:{effort['source_set_id']}"
        slot = sha256(identity.encode()).hexdigest()[:24]
        directory.mkdir(parents=True, exist_ok=True)
        png = render_graph(samples, summary)
        digest = sha256(png).hexdigest()
        filename = f"fitness-tracker-heart-rate-{slot}-{digest}.png"
        (directory / filename).write_bytes(png)
        samples.to_csv(directory / filename.replace(".png", ".csv"), index_label="time")
        return {
            **summary,
            "file": filename,
            "sha256": digest,
            "source_set_id": effort["source_set_id"],
            "sample_count": len(samples),
        }


def _interval(workout: dict[str, Any], effort: dict[str, Any]) -> tuple[pd.Timestamp, pd.Timestamp]:
    if not effort.get("source_set_id") or not effort.get("completed_at"):
        msg = "Missing validated Hevy completion timestamp; graph omitted"
        raise ValueError(msg)
    duration = float(effort.get("duration_seconds") or 0)
    distance = float(effort.get("distance_meters") or 0)
    if not 0 < duration <= 86400 or not isfinite(distance) or distance <= 0:
        msg = "Invalid cardio duration or distance; graph omitted"
        raise ValueError(msg)
    end = pd.Timestamp(effort["completed_at"])
    start = end - pd.Timedelta(seconds=duration)
    lower = datetime.fromtimestamp(workout["start_time"], UTC)
    upper = datetime.fromtimestamp(workout["end_time"], UTC)
    if end.tzinfo is None or not lower <= start < end <= upper:
        msg = "Estimated cardio interval is outside the Workout; graph omitted"
        raise ValueError(msg)
    return start.tz_convert("UTC"), end.tz_convert("UTC")


def _identity(items: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    first = items[0]
    return {
        "hevy_workout_item_id": first["hevy_workout_item_id"],
        "set_index": 0,
        "source_hevy_workout_item_ids": [i["hevy_workout_item_id"] for i in items],
        "kind": kind,
        "title": "Full superset"
        if kind == "concept2_superset"
        else f"{first['name']} — Set comparison",
    }


# These notes describe a chart that is still drawn, so it must still replace older charts.
def _overlay_omissions(
    identity: dict[str, Any], omissions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    return [{**identity, **omission, "omitted": "heart_rate"} for omission in omissions]


def _complete_efforts(
    items: list[dict[str, Any]], recordings: list[RecordedEffort]
) -> list[RecordedEffort]:
    expected = {(i["hevy_workout_item_id"], s["index"]) for i in items for s in i["sets"]}
    selected = [e for e in recordings if (e.item_id, e.index) in expected]
    if (
        not expected
        or len(selected) != len(expected)
        or {(e.item_id, e.index) for e in selected} != expected
    ):
        msg = "Not every performed Set has supported Concept2 samples; complete chart omitted"
        raise ValueError(msg)
    return sorted(selected, key=lambda effort: effort.index)


def _save_graph(content: bytes, identity: dict[str, Any], directory: Path) -> dict[str, Any]:
    digest = sha256(content).hexdigest()
    kind = identity["kind"].removeprefix("concept2_")
    file = f"fitness-tracker-pace-{identity['hevy_workout_item_id']}-{kind}-{digest}.png"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / file).write_bytes(content)
    return {**identity, "file": file, "sha256": digest}


def _save_comparison_heart_rates(
    samples: dict[int, HeartRateTrace], graph: dict[str, Any], directory: Path
) -> list[dict[str, Any]]:
    summaries = []
    for index, trace in samples.items():
        frame = trace.samples
        file = graph["file"].replace(".png", f"-set-{index + 1}-heart-rate.csv")
        frame.assign(source=trace.source).to_csv(directory / file, index_label="time")
        summaries.append(
            {
                "set_index": index,
                "source": trace.source,
                "mean_bpm": float(frame["mean"].mean()),
                "max_bpm": float(frame["max"].max()),
                "sample_count": len(frame),
                "file": file,
            }
        )
    return summaries
