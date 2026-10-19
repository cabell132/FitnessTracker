"""Validated continuous and interval recordings shared by comparison and superset figures."""

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from pydantic import BaseModel, TypeAdapter

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.concept2.types import Effort, NonnegativeInt
from fitness_tracker.apis.concept2.timing import (
    StrokeTimingEstimate,
    StrokeTimingSelection,
    estimate_stroke_timing,
)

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
    hr: NonnegativeInt | None = None


def _samples(
    document: ResultDocument, position: int, duration_estimate: StrokeTimingEstimate | None
) -> pd.DataFrame:
    if document.raw_strokes is None:
        msg = "Missing Concept2 samples"
        raise ValueError(msg)
    rows = TypeAdapter(list[_Sample]).validate_python(document.raw_strokes.get("data"))
    frame = pd.DataFrame(
        [row.model_dump() for row in rows], columns=pd.Index(["t", "p", "d", "hr"]), dtype=float
    )
    effort = document.result.efforts()[position]
    if document.result.workout_type not in CONTINUOUS:
        frame = _interval_samples(frame, document, position)
    if len(frame) < 2:
        msg = "At least two Concept2 samples are required"
        raise ValueError(msg)
    _validate_sample_bounds(frame, effort)
    frame = _align_samples(frame, duration_estimate)
    frame["pace"] = frame.p.replace(0, np.nan) / 10
    if frame.pace.count() < 2:
        msg = "At least two usable pace samples are required"
        raise ValueError(msg)
    timed = pd.Series(frame.pace.to_numpy(), index=pd.to_timedelta(frame.seconds, unit="s"))
    frame["smooth"] = timed.rolling("30s", center=True, min_periods=1).median().to_numpy()
    frame.loc[frame.p.eq(0), "smooth"] = np.nan
    return frame


def _align_samples(
    frame: pd.DataFrame, duration_estimate: StrokeTimingEstimate | None
) -> pd.DataFrame:
    frame["seconds"], frame["distance"] = frame.t / 10, frame.d / 10
    if duration_estimate is not None:
        frame["seconds"] -= duration_estimate.removed_idle_tenths / 10
    return frame


def _interval_samples(frame: pd.DataFrame, document: ResultDocument, position: int) -> pd.DataFrame:
    # Time may keep rising across rest; either reset identifies the next interval.
    boundary = frame.t.diff().lt(0) | frame.d.diff().lt(0)
    groups = list(frame.groupby(boundary.cumsum(), sort=False))
    efforts = document.result.efforts()
    if len(groups) != len(efforts):
        msg = "Concept2 stroke resets do not match the interval count"
        raise ValueError(msg)
    selected = groups[position][1].copy()
    _validate_sample_order(selected)
    effort = efforts[position]
    # A final stroke can land beyond the recorded finish. Exclude it, rather than
    # stretching the effort or allowing rest samples into smoothing/HR windows.
    return selected.loc[
        selected.t.le(effort.time) & (selected.d.isna() | selected.d.le(effort.distance * 10))
    ].copy()


def _validate_sample_order(frame: pd.DataFrame) -> None:
    if not frame.t.is_monotonic_increasing or frame.t.duplicated().any():
        msg = "Sample times must increase within the effort"
        raise ValueError(msg)
    if frame.d.notna().any() and (frame.d.isna().any() or not frame.d.is_monotonic_increasing):
        msg = "Sample distances must increase within the effort"
        raise ValueError(msg)


def _validate_sample_bounds(frame: pd.DataFrame, effort: Effort) -> None:
    _validate_sample_order(frame)
    if frame.t.max() > effort.time:
        msg = "Sample times must increase within the effort"
        raise ValueError(msg)
    if frame.d.notna().any() and frame.d.max() > effort.distance * 10:
        msg = "Sample distances must increase within the effort"
        raise ValueError(msg)


@dataclass
class RecordedEffort:
    """One linked Set with native pace units and the selected canonical interval."""

    item_id: int
    index: int
    document: ResultDocument
    interval: tuple[pd.Timestamp, pd.Timestamp] | None
    position: int = 0
    duration_estimate: StrokeTimingEstimate | None = None
    samples: pd.DataFrame = field(init=False)
    effort: Effort = field(init=False)

    def __post_init__(self) -> None:
        """Select a linked work interval before validating and smoothing its samples.

        Raises:
            ValueError: If machine, workout type or measurements are unsupported.
        """
        result = self.document.result
        if result.type not in MACHINES or not result.efforts():
            msg = "Comparison charts require supported continuous or interval Concept2 efforts"
            raise ValueError(msg)
        if not 0 <= self.position < len(result.efforts()):
            msg = "Linked Concept2 interval position is outside the recording"
            raise ValueError(msg)
        self.effort = result.efforts()[self.position]
        if self.effort.distance <= 0 or self.effort.time <= 0:
            msg = "Concept2 time and distance must be positive"
            raise ValueError(msg)
        if self.duration_estimate is not None:
            selection = StrokeTimingSelection(
                reference_position=self.duration_estimate.reference_position,
                source_fingerprint=self.duration_estimate.source_fingerprint,
            )
            current = estimate_stroke_timing(self.document, self.position, selection)
            if current != self.duration_estimate:
                msg = "Stroke timing estimate differs from its current source recording"
                raise ValueError(msg)
        self.samples = _samples(self.document, self.position, self.duration_estimate)

    @property
    def machine(self) -> str:
        """Return the native machine type."""
        return self.document.result.type

    @property
    def seconds(self) -> float:
        """Return recorded or selected stroke-estimated work seconds."""
        if self.duration_estimate is not None:
            return self.duration_estimate.duration_tenths / 10
        return self.effort.time / 10

    @property
    def duration_is_estimated(self) -> bool:
        """Whether stroke evidence adjusted the recorded work duration."""
        return self.duration_estimate is not None

    @property
    def distance(self) -> int:
        """Return metres travelled."""
        return self.effort.distance

    @property
    def unit(self) -> str:
        """Return the machine's native pace unit."""
        return "/km" if self.machine == "bike" else "/500 m"

    @property
    def average(self) -> float:
        """Return average pace seconds in the native unit."""
        return self.seconds / self.distance * (1000 if self.machine == "bike" else 500)


@dataclass
class HeartRateTrace:
    samples: pd.DataFrame
    source: str
    set_index: int | None = None


def concept2_heart_rate(effort: RecordedEffort) -> HeartRateTrace | None:
    """Use stroke heart rate only when it forms a changing, complete work trace.

    Args:
        effort (RecordedEffort): Selected Concept2 work interval.

    Returns:
        HeartRateTrace | None: Stroke samples, or None when the trace is unusable.
    """
    if effort.samples.hr.isna().any() or (effort.samples.hr <= 0).any():
        return None
    if effort.samples.hr.nunique() < 2:
        return None
    timestamps = pd.to_timedelta(effort.samples.seconds, unit="s")
    if effort.interval is not None:
        timestamps = effort.interval[0] + timestamps
    bpm = effort.samples.hr.to_numpy()
    samples = pd.DataFrame({"mean": bpm, "min": bpm, "max": bpm}, index=timestamps)
    return HeartRateTrace(samples, "concept2", effort.index)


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
