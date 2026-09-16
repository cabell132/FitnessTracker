"""Generate comparable per-effort pace panels from recorded Concept2 strokes."""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from math import ceil, floor, isfinite, nan
from pathlib import Path
from statistics import median

from matplotlib.axes import Axes
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter
from pydantic import BaseModel, TypeAdapter

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.concept2.types import NonnegativeInt, ResultPayload

_COLORS = ("#087f8c", "#5661bf", "#bb6438")
_MACHINES = {
    "skierg": "SKIERG",
    "rower": "ROWERG",
    "dynamic": "DYNAMIC ROWER",
    "slides": "ROWER ON SLIDES",
}
_CONTINUOUS = {
    "JustRow",
    "FixedDistanceSplits",
    "FixedTimeSplits",
    "FixedCalorie",
    "FixedWattMinute",
}


class _Stroke(BaseModel):
    t: NonnegativeInt
    p: NonnegativeInt


@dataclass(frozen=True)
class _Panel:
    result: ResultPayload
    strokes: list[_Stroke]
    stroke_rate: int | None


def generate_pace_graph(documents: Sequence[ResultDocument], output: Path) -> Path:
    """Write a PNG of continuous rowing or skiing efforts in the supplied order.

    Args:
        documents (Sequence[ResultDocument]): Recorded efforts including raw strokes.
        output (Path): Destination PNG; an existing file is never overwritten.

    Returns:
        Path: The generated PNG, suitable for a session attachment.

    Raises:
        ValueError: If efforts lack usable strokes, mix sessions, or contain intervals.
    """
    if output.suffix.lower() != ".png":
        msg = "Pace graphs must be written to a .png file."
        raise ValueError(msg)
    panels = _prepare_panels(documents)
    figure = _render(panels)
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with output.open("xb") as file:
            figure.savefig(file, format="png", dpi=180, facecolor=figure.get_facecolor())
    finally:
        figure.clear()
    return output


def _prepare_panels(documents: Sequence[ResultDocument]) -> list[_Panel]:
    if not documents:
        msg = "Supply at least one Concept2 effort."
        raise ValueError(msg)
    identities = {
        (d.result.user_id, d.result.type, d.result.date.date(), d.result.timezone)
        for d in documents
    }
    keys = {(d.result.user_id, d.result.id) for d in documents}
    if len(identities) != 1 or len(keys) != len(documents):
        msg = "Supply distinct efforts from the same account, machine type and local day/timezone."
        raise ValueError(msg)
    return [_prepare_panel(document) for document in documents]


def _prepare_panel(document: ResultDocument) -> _Panel:
    result = document.result
    if result.type not in _MACHINES or result.workout_type not in _CONTINUOUS:
        msg = "Pace graphs currently support continuous rowing/SkiErg results; interval entries need explicit stroke segmentation."
        raise ValueError(msg)
    if not result.distance or not result.time or document.raw_strokes is None:
        msg = "Each effort needs positive distance, duration and recorded strokes."
        raise ValueError(msg)
    strokes = TypeAdapter(list[_Stroke]).validate_python(document.raw_strokes.get("data"))
    if not any(stroke.p > 0 for stroke in strokes):
        msg = "Effort has no usable pace samples."
        raise ValueError(msg)
    if any(a.t >= b.t for a, b in pairwise(strokes)) or strokes[-1].t > result.time:
        msg = "Stroke times must increase within the recorded effort duration."
        raise ValueError(msg)
    rate = document.raw_result.get("stroke_rate")
    return _Panel(result, strokes, rate if type(rate) is int and rate > 0 else None)


def _render(panels: list[_Panel]) -> Figure:
    count = len(panels)
    height = 3 + 2.35 * count
    figure = Figure(figsize=(11, height), facecolor="#f5f7fa")
    FigureCanvasAgg(figure)
    axes = figure.subplots(count, 1, sharex=True, sharey=True, squeeze=False)
    figure.subplots_adjust(
        top=1 - 2 / height, bottom=1.35 / height, left=0.105, right=0.955, hspace=0.58
    )
    _header(figure, panels)
    bounds = _pace_bounds(panels)
    longest = max(panel.result.time / 10 for panel in panels)
    for index, panel in enumerate(panels):
        axis = axes[index, 0]
        _plot_panel(axis, panel, index)
        axis.set_ylim(bounds[1], bounds[0])
        axis.set_yticks(range(ceil(bounds[0] / 15) * 15, floor(bounds[1] / 15) * 15 + 1, 15))
        axis.set_xlim(0, longest * 1.045)
        axis.axvspan(panel.result.time / 10, longest * 1.045, color="#edf1f5", zorder=0)
    axes[-1, 0].set_xlabel("Seconds from the start of each effort", labelpad=13, color="#536674")
    figure.text(
        0.065,
        0.32 / height,
        "Same scales in every panel. Shaded area begins after the set finishes.\nRecorded stroke data; zero pace readings omitted. Rest periods are not shown.",
        fontsize=9,
        color="#687b87",
        linespacing=1.7,
    )
    return figure


def _header(figure: Figure, panels: list[_Panel]) -> None:
    height = figure.get_figheight()
    result = panels[0].result
    distance = sum(panel.result.distance for panel in panels)
    time = sum(panel.result.time for panel in panels) / 10
    figure.text(
        0.065,
        1 - 0.45 / height,
        f"{_MACHINES[result.type]}  /  SESSION REVIEW",
        fontsize=20,
        weight="bold",
        color="#526471",
    )
    figure.text(
        0.065,
        1 - 0.95 / height,
        f"{result.date:%d %B %Y}   •   {distance:,} m total   •   {_precise_time(time)} working time",
        fontsize=12,
        color="#536674",
    )
    handles = [
        Line2D([0], [0], color="#284959", lw=2.5, label="Pace · 3-stroke median"),
        Line2D([0], [0], color="#284959", alpha=0.25, lw=1.2, label="Individual strokes"),
        Line2D([0], [0], color="#284959", lw=1.2, linestyle="--", label="Set average"),
    ]
    figure.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.057, 1 - 1.15 / height),
        ncol=3,
        frameon=False,
        fontsize=10,
    )


def _pace_bounds(panels: list[_Panel]) -> tuple[float, float]:
    values = [stroke.p / 10 for panel in panels for stroke in panel.strokes if stroke.p > 0]
    values.extend(panel.result.time / 10 * 500 / panel.result.distance for panel in panels)
    return max(0, floor(min(values) / 5) * 5 - 1), ceil(max(values) / 5) * 5


def _plot_panel(axis: Axes, panel: _Panel, index: int) -> None:
    color = _COLORS[index % len(_COLORS)]
    duration = panel.result.time / 10
    pace = [stroke.p / 10 if stroke.p else nan for stroke in panel.strokes]
    smooth = [_smooth(pace, i) for i in range(len(pace))]
    times = [stroke.t / 10 for stroke in panel.strokes]
    axis.set_facecolor("white")
    axis.plot(times, pace, color=color, alpha=0.25, linewidth=1.25)
    axis.plot(times, smooth, color=color, linewidth=2.4)
    axis.hlines(
        duration * 500 / panel.result.distance,
        0,
        duration,
        color=color,
        linestyle=(0, (4, 4)),
        linewidth=1.2,
        alpha=0.85,
    )
    axis.axvline(duration, color=color, alpha=0.3, linewidth=1)
    _panel_labels(axis, panel, index)
    _style_axis(axis)


def _panel_labels(axis: Axes, panel: _Panel, index: int) -> None:
    color = _COLORS[index % len(_COLORS)]
    duration = panel.result.time / 10
    average = duration * 500 / panel.result.distance
    stats = f"{duration:.1f} s   |   {_precise_time(average)} /500 m avg"
    if panel.stroke_rate is not None:
        stats += f"   |   {panel.stroke_rate} spm"
    axis.text(
        0,
        1.12,
        f"{index + 1:02d}   {panel.result.distance} m",
        transform=axis.transAxes,
        fontsize=15,
        weight="bold",
        color=color,
    )
    axis.text(1, 1.12, stats, transform=axis.transAxes, ha="right", fontsize=11, color="#536674")
    axis.text(
        duration * 0.99,
        0.04,
        f"Finish {duration:.1f}s",
        transform=axis.get_xaxis_transform(),
        ha="right",
        va="bottom",
        fontsize=9,
        color=color,
    )


def _style_axis(axis: Axes) -> None:
    axis.yaxis.set_major_formatter(
        FuncFormatter(lambda value, _: f"{int(value // 60)}:{int(value % 60):02d}")
    )
    axis.tick_params(axis="both", length=0, pad=8, labelbottom=True, colors="#536674")
    axis.set_ylabel("Pace /500 m\nFaster at top", fontsize=10, labelpad=12, color="#536674")
    axis.grid(axis="y", color="#e5ebef", linewidth=0.8)
    axis.set_axisbelow(True)
    for spine in axis.spines.values():
        spine.set_visible(False)


def _smooth(pace: list[float], index: int) -> float:
    if not isfinite(pace[index]):
        return nan
    return median(value for value in pace[max(0, index - 1) : index + 2] if isfinite(value))


def _precise_time(seconds: float) -> str:
    minutes, tenths = divmod(round(seconds * 10), 600)
    return f"{minutes}:{tenths / 10:04.1f}"
