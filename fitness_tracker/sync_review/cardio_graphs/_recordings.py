"""Validated continuous recordings shared by comparison and superset figures."""

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from pydantic import BaseModel, TypeAdapter

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.concept2.types import NonnegativeInt

MACHINES = {
    "bike": "BikeErg",
    "skierg": "SkiErg",
    "rower": "RowErg",
    "slides": "RowErg",
    "dynamic": "RowErg",
}
CONTINUOUS = {
    "JustRow",
    "FixedDistanceSplits",
    "FixedTimeSplits",
    "FixedCalorie",
    "FixedWattMinute",
}


class _Sample(BaseModel):
    t: NonnegativeInt
    p: NonnegativeInt
    d: NonnegativeInt | None = None


def _samples(document: ResultDocument) -> pd.DataFrame:
    if document.raw_strokes is None:
        msg = "Missing Concept2 samples"
        raise ValueError(msg)
    rows = TypeAdapter(list[_Sample]).validate_python(document.raw_strokes.get("data"))
    if len(rows) < 2:
        msg = "At least two Concept2 samples are required"
        raise ValueError(msg)
    frame = pd.DataFrame([row.model_dump() for row in rows], dtype=float)
    _validate_sample_bounds(frame, document)
    frame["seconds"], frame["distance"] = frame.t / 10, frame.d / 10
    frame["pace"] = frame.p.replace(0, np.nan) / 10
    if frame.pace.count() < 2:
        msg = "At least two usable pace samples are required"
        raise ValueError(msg)
    timed = pd.Series(frame.pace.to_numpy(), index=pd.to_timedelta(frame.seconds, unit="s"))
    frame["smooth"] = timed.rolling("15s", center=True, min_periods=1).median().to_numpy()
    frame.loc[frame.p.eq(0), "smooth"] = np.nan
    return frame


def _validate_sample_bounds(frame: pd.DataFrame, document: ResultDocument) -> None:
    if (
        not frame.t.is_monotonic_increasing
        or frame.t.duplicated().any()
        or frame.t.max() > document.result.time
    ):
        msg = "Sample times must increase within the effort"
        raise ValueError(msg)
    if frame.d.notna().any() and (
        frame.d.isna().any()
        or not frame.d.is_monotonic_increasing
        or frame.d.max() > document.result.distance * 10
    ):
        msg = "Sample distances must increase within the effort"
        raise ValueError(msg)


@dataclass
class RecordedEffort:
    """One linked Set with native pace units and the selected canonical interval."""

    item_id: int
    index: int
    document: ResultDocument
    interval: tuple[pd.Timestamp, pd.Timestamp] | None
    samples: pd.DataFrame = field(init=False)

    def __post_init__(self) -> None:
        """Reject unsupported segmentation before plotting a continuous recording.

        Raises:
            ValueError: If machine, workout type or measurements are unsupported.
        """
        result = self.document.result
        if result.type not in MACHINES or result.workout_type not in CONTINUOUS:
            msg = "Comparison charts require supported continuous Concept2 efforts"
            raise ValueError(msg)
        if result.distance <= 0 or result.time <= 0:
            msg = "Concept2 time and distance must be positive"
            raise ValueError(msg)
        self.samples = _samples(self.document)

    @property
    def machine(self) -> str:
        """Return the native machine type."""
        return self.document.result.type

    @property
    def seconds(self) -> float:
        """Return exact work seconds."""
        return self.document.result.time / 10

    @property
    def distance(self) -> int:
        """Return metres travelled."""
        return self.document.result.distance

    @property
    def unit(self) -> str:
        """Return the machine's native pace unit."""
        return "/km" if self.machine == "bike" else "/500 m"

    @property
    def average(self) -> float:
        """Return average pace seconds in the native unit."""
        return self.seconds / self.distance * (1000 if self.machine == "bike" else 500)


@dataclass
class RecordingReview:
    """Recorded evidence and omissions, with the complete plan for superset coverage."""

    plan: dict[str, Any]
    efforts: list[RecordedEffort] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    linked_item_ids: set[int] = field(default_factory=set)


@dataclass
class Superset:
    """Nonoverlapping intervals in execution order; gaps are estimated transitions."""

    efforts: list[RecordedEffort]

    def __post_init__(self) -> None:
        """Require complete timing and reject overlaps instead of inventing rest.

        Raises:
            ValueError: If timing is missing or efforts overlap.
        """
        if not self.efforts or any(e.interval is None for e in self.efforts):
            msg = "Superset timing is incomplete"
            raise ValueError(msg)
        self.efforts = sorted(self.efforts, key=lambda effort: self.interval(effort)[0])
        if any(
            self.interval(a)[1] > self.interval(b)[0]
            for a, b in zip(self.efforts, self.efforts[1:], strict=False)
        ):
            msg = "Superset efforts overlap; rest cannot be inferred"
            raise ValueError(msg)

    @staticmethod
    def interval(effort: RecordedEffort) -> tuple[pd.Timestamp, pd.Timestamp]:
        """Return the validated effort interval.

        Args:
            effort (RecordedEffort): Effort with validated timing.

        Returns:
            tuple[pd.Timestamp, pd.Timestamp]: UTC start and end.
        """
        assert effort.interval is not None
        return effort.interval

    @property
    def start(self) -> pd.Timestamp:
        """Return the first effort start."""
        return self.interval(self.efforts[0])[0]

    @property
    def end(self) -> pd.Timestamp:
        """Return the last effort finish."""
        return self.interval(self.efforts[-1])[1]

    @property
    def gaps(self) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
        """Return positive gaps between consecutive efforts."""
        return [
            (self.interval(a)[1], self.interval(b)[0])
            for a, b in zip(self.efforts, self.efforts[1:], strict=False)
            if self.interval(a)[1] < self.interval(b)[0]
        ]

    def heart_rate_stats(self, samples: pd.DataFrame) -> dict[str, float | int]:
        """Exclude rest timestamps from maximum minute peaks and mean minute averages.

        Args:
            samples (pd.DataFrame): Validated UTC minute summaries.

        Returns:
            dict[str, float | int]: Work-only maximum, mean and sample count.

        Raises:
            ValueError: If there are no active-effort samples.
        """
        active = np.zeros(len(samples), dtype=bool)
        for effort in self.efforts:
            start, end = self.interval(effort)
            active |= (samples.index >= start) & (samples.index <= end)
        work = samples.loc[active]
        if work.empty:
            msg = "No heart-rate samples within active efforts"
            raise ValueError(msg)
        return {
            "max_bpm": float(work["max"].max()),
            "mean_bpm": float(work["mean"].mean()),
            "sample_count": len(work),
        }
