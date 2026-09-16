"""Reusable comparison and dual-axis superset figures with native pace units."""

from io import BytesIO
from math import ceil

import pandas as pd
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MultipleLocator

from fitness_tracker.sync_review.cardio_graphs._recordings import MACHINES, RecordedEffort, Superset

COLORS = ("#087f8c", "#7559b5", "#d47a25", "#3974b5", "#b24983", "#718329")
MACHINE_COLORS = {
    "bike": COLORS[0],
    "skierg": COLORS[1],
    "rower": COLORS[2],
    "slides": COLORS[2],
    "dynamic": COLORS[2],
}
BG, MUTED, RED = "#f4f7fa", "#647585", "#c93c56"


def _duration(value: float) -> str:
    tenths = round(value * 10)
    return f"{tenths // 600}:{tenths % 600 / 10:04.1f}"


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


def render_comparison(efforts: list[RecordedEffort]) -> bytes:
    """Overlay Sets by distance, falling back to elapsed time if distances are absent.

    Args:
        efforts (list[RecordedEffort]): Nonempty same-machine recordings in Set order.

    Returns:
        bytes: PNG with exact durations and average paces.

    Raises:
        ValueError: If no efforts or multiple machine types are supplied.
    """
    if not efforts or len({e.machine for e in efforts}) != 1:
        msg = "Comparison requires recordings from one machine"
        raise ValueError(msg)
    rows = ceil(len(efforts) / 3)
    figure = Figure(figsize=(13, 7.5 + 0.55 * (rows - 1)), facecolor=BG)
    first = efforts[0]
    figure.text(
        0.08,
        0.93,
        f"{MACHINES[first.machine]}  |  {len(efforts)}-set comparison",
        fontsize=22,
        weight="bold",
    )
    figure.text(
        0.08, 0.883, f"{first.document.result.date:%d %B %Y}  ·  Pace {first.unit}", color=MUTED
    )
    axis = figure.add_subplot()
    figure.subplots_adjust(left=0.08, right=0.95, bottom=0.22 + 0.04 * rows, top=0.79)
    _comparison_lines(axis, efforts)
    _comparison_stats(figure, efforts)
    figure.text(
        0.08,
        0.025,
        "Lines: 15-second moving median of recorded pace. Averages use exact Concept2 time and distance.",
        color=MUTED,
        fontsize=9,
    )
    return _png(figure)


def _comparison_lines(axis: Axes, efforts: list[RecordedEffort]) -> None:
    _style(axis)
    distance = all(e.samples.distance.notna().all() for e in efforts)
    column = "distance" if distance else "seconds"
    for number, effort in enumerate(efforts):
        axis.plot(
            effort.samples[column],
            effort.samples.smooth,
            color=COLORS[number % len(COLORS)],
            linewidth=2,
            label=f"Set {effort.index + 1}",
        )
    axis.invert_yaxis()
    axis.yaxis.set_major_formatter(FuncFormatter(_pace))
    axis.set_xlim(0, max(e.distance if distance else e.seconds for e in efforts))
    axis.set_xlabel(
        "Distance into each set (m)" if distance else "Seconds into each set", labelpad=12
    )
    axis.set_ylabel(f"Pace {efforts[0].unit}  ·  faster ↑", labelpad=12)
    axis.legend(loc="upper right", ncol=min(len(efforts), 6), fontsize=9)


def _comparison_stats(figure: Figure, efforts: list[RecordedEffort]) -> None:
    for number, effort in enumerate(efforts):
        x, y = 0.08 + (number % 3) * 0.30, 0.08 + 0.045 * ((len(efforts) - 1) // 3 - number // 3)
        figure.text(
            x,
            y + 0.026,
            f"SET {effort.index + 1}  ·  {effort.distance:,} m",
            color=COLORS[number % len(COLORS)],
            weight="bold",
            fontsize=10,
        )
        figure.text(
            x,
            y,
            f"{_duration(effort.seconds)} total  ·  {_duration(effort.average)} {effort.unit} avg",
            fontsize=11,
        )


def render_superset(group: Superset, samples: pd.DataFrame | None) -> bytes:
    """Plot all efforts on one pace axis with optional heart rate on the right.

    Args:
        group (Superset): Complete, nonoverlapping execution intervals.
        samples (pd.DataFrame | None): Complete minute coverage or unavailable evidence.

    Returns:
        bytes: Combined PNG with shaded transitions and work-only HR statistics.
    """
    figure = Figure(figsize=(17, 9), facecolor=BG)
    axis = figure.add_subplot()
    figure.subplots_adjust(left=0.085, right=0.915, top=0.735, bottom=0.16)
    _timeline_header(figure, group)
    _timeline_pace(axis, group)
    handles, labels = axis.get_legend_handles_labels()
    if samples is not None:
        hr = _heart_rate(axis, (group, samples))
        extra_handles, extra_labels = hr.get_legend_handles_labels()
        handles, labels = handles + extra_handles, labels + extra_labels
        stats = group.heart_rate_stats(samples)
        figure.text(
            0.65,
            0.842,
            f"WORK HR  ·  Max {stats['max_bpm']:.0f} bpm  ·  Mean {stats['mean_bpm']:.0f} bpm",
            color=RED,
            fontsize=12,
            weight="bold",
            va="center",
        )
    else:
        figure.text(0.65, 0.842, "Heart rate unavailable", color=MUTED, fontsize=12)
    figure.legend(
        handles,
        labels,
        loc="center left",
        bbox_to_anchor=(0.08, 0.792),
        frameon=False,
        ncol=len(labels),
    )
    _timeline_notes(figure)
    return _png(figure)


def _timeline_header(figure: Figure, group: Superset) -> None:
    names = list(dict.fromkeys(MACHINES[e.machine].replace("Erg", "") for e in group.efforts))
    start, end = group.start.tz_convert("Europe/London"), group.end.tz_convert("Europe/London")
    elapsed = (group.end - group.start).total_seconds()
    work = sum(e.seconds for e in group.efforts)
    figure.text(0.085, 0.94, "Full superset  |  " + " → ".join(names), fontsize=24, weight="bold")
    figure.text(
        0.085,
        0.892,
        f"{start:%d %B %Y}  ·  {len(group.efforts)} efforts  ·  {start:%H:%M}-{end:%H:%M %Z}",
        fontsize=12,
        color=MUTED,
    )
    figure.text(
        0.085,
        0.842,
        f"{_duration(elapsed)} elapsed    ·    {_duration(work)} work    ·    ≈{_pace(elapsed - work)} rest / transitions",
        fontsize=13,
    )


def _timeline_pace(axis: Axes, group: Superset) -> None:
    _style(axis)
    for start, end in group.gaps:
        left, right = (
            (start - group.start).total_seconds() / 60,
            (end - group.start).total_seconds() / 60,
        )
        axis.axvspan(left, right, color="#d9e1e9", alpha=0.65, linewidth=0)
        axis.text(
            (left + right) / 2,
            0.035,
            f"≈{_pace((end - start).total_seconds())}",
            transform=axis.get_xaxis_transform(),
            ha="center",
            va="bottom",
            fontsize=8,
            color=MUTED,
        )
    _effort_lines(axis, group)
    axis.invert_yaxis()
    axis.yaxis.set_major_formatter(FuncFormatter(_pace))
    axis.set_ylabel("Pace (min:sec)  ·  faster ↑", weight="bold", labelpad=15)
    axis.set_xlabel("Minutes from the start of the superset", labelpad=12)
    axis.set_xlim(0, (group.end - group.start).total_seconds() / 60)


def _effort_lines(axis: Axes, group: Superset) -> None:
    labeled = set()
    for effort in group.efforts:
        start, end = group.interval(effort)
        left, right = (
            (start - group.start).total_seconds() / 60,
            (end - group.start).total_seconds() / 60,
        )
        color = MACHINE_COLORS[effort.machine]
        label = (
            f"{MACHINES[effort.machine]} ({effort.unit})" if effort.machine not in labeled else None
        )
        axis.plot(
            left + effort.samples.seconds / 60,
            effort.samples.smooth,
            color=color,
            linewidth=2.2,
            label=label,
        )
        labeled.add(effort.machine)
        axis.plot(
            [left, right],
            [1.015, 1.015],
            color=color,
            linewidth=4,
            transform=axis.get_xaxis_transform(),
            clip_on=False,
            solid_capstyle="butt",
        )
        axis.text(
            (left + right) / 2,
            1.035,
            f"{MACHINES[effort.machine].replace('Erg', '')} {effort.index + 1}",
            transform=axis.get_xaxis_transform(),
            ha="center",
            va="bottom",
            color=color,
            fontsize=9,
            weight="bold",
        )


def _heart_rate(axis: Axes, evidence: tuple[Superset, pd.DataFrame]) -> Axes:
    group, samples = evidence
    hr = axis.twinx()
    hr.tick_params(length=0, pad=8, colors=RED)
    for spine in hr.spines.values():
        spine.set_visible(False)
    x = (samples.index - group.start).total_seconds() / 60
    hr.plot(
        x, samples["mean"], color=RED, linewidth=2, linestyle="--", alpha=0.85, label="Heart rate"
    )
    hr.set_ylabel("Heart rate (bpm)", color=RED, weight="bold", labelpad=15)
    hr.yaxis.set_major_locator(MultipleLocator(20))
    return hr


def _timeline_notes(figure: Figure) -> None:
    figure.text(
        0.085,
        0.065,
        "Shaded gaps = estimated rest / transitions. Finish times may have minute precision; starts are inferred from exact effort durations.",
        color=MUTED,
        fontsize=10,
    )
    figure.text(
        0.085,
        0.032,
        "Pace: BikeErg /km; SkiErg and RowErg /500 m. Lines use a 15-second moving median. Heart rate: Apple Health minute averages, including rest.",
        color=MUTED,
        fontsize=10,
    )
    figure.text(
        0.085,
        0.008,
        "HR statistics exclude rest by sample timestamp: max uses minute peaks; mean uses minute averages. Minute summaries can straddle effort boundaries.",
        color=MUTED,
        fontsize=9,
    )
