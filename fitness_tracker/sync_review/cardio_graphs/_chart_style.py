"""Shared pace, heart-rate display, palette and PNG styling for cardio figures."""

from io import BytesIO

import pandas as pd
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from fitness_tracker.sync_review.cardio_graphs._recordings import HeartRateTrace, RecordedEffort

COLORS = ("#087f8c", "#7559b5", "#d47a25", "#3974b5", "#b24983", "#718329")
MACHINE_COLORS = {
    "bike": COLORS[0],
    "skierg": COLORS[1],
    "rower": COLORS[2],
    "slides": COLORS[2],
    "dynamic": COLORS[2],
}
BG, MUTED, RED = "#f4f7fa", "#647585", "#c93c56"
HR_COLORS = (RED, "#a12a30", "#e65e68", "#8f3245", "#d94343", "#b64b5d")


def _duration(value: float) -> str:
    tenths = round(value * 10)
    return f"{tenths // 600}:{tenths % 600 / 10:04.1f}"


def _effort_duration(effort: RecordedEffort) -> str:
    prefix = "≈" if effort.duration_is_estimated else ""
    return f"{prefix}{_duration(effort.seconds)} total"


def _pace(value: float, _position: float = 0) -> str:
    seconds = round(value)
    return f"{seconds // 60}:{seconds % 60:02}"


def _style(axis: Axes) -> None:
    axis.set_facecolor("white")
    axis.grid(axis="y", color="#e4eaf0", linewidth=0.8)
    axis.set_axisbelow(True)
    axis.tick_params(length=0, pad=8, colors=MUTED)
    for spine in axis.spines.values():
        spine.set_visible(False)


def _png(figure: Figure) -> bytes:
    output = BytesIO()
    figure.savefig(output, format="png", dpi=180, facecolor=BG)
    return output.getvalue()


def _display_heart_rate(trace: HeartRateTrace) -> pd.Series:
    samples = trace.samples["mean"]
    if trace.source == "concept2":
        return samples.rolling("30s", center=True, min_periods=1).mean()
    return samples
