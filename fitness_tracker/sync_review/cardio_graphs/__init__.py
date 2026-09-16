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
