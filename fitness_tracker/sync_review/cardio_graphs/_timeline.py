"""Elapsed-time superset figures with pace and heart-rate evidence."""

import pandas as pd
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MultipleLocator

from fitness_tracker.sync_review.cardio_graphs._recordings import MACHINES, HeartRateTrace, Superset
from fitness_tracker.sync_review.cardio_graphs._chart_style import (
    BG,
    MUTED,
    RED,
    MACHINE_COLORS,
    _duration,
    _pace,
    _style,
    _png,
    _display_heart_rate,
)


def render_superset(group: Superset, traces: list[HeartRateTrace]) -> bytes:
    """Plot all efforts on one pace axis with optional heart rate on the right.

    Args:
        group (Superset): Complete, nonoverlapping execution intervals.
        traces (list[HeartRateTrace]): Source-labelled heart-rate segments.

    Returns:
        bytes: Combined PNG with shaded transitions and work-only HR statistics.
    """
    figure = Figure(figsize=(17, 9), facecolor=BG)
    axis = figure.add_subplot()
    figure.subplots_adjust(left=0.085, right=0.915, top=0.735, bottom=0.16)
    _timeline_header(figure, group)
    _timeline_pace(axis, group)
    handles, labels = axis.get_legend_handles_labels()
    if traces:
        hr = _heart_rate(axis, (group, traces))
        extra_handles, extra_labels = hr.get_legend_handles_labels()
        handles, labels = handles + extra_handles, labels + extra_labels
        samples = pd.concat([trace.samples for trace in traces]).sort_index()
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
    _timeline_notes(figure, traces, group)
    return _png(figure)


def _timeline_header(figure: Figure, group: Superset) -> None:
    names = list(dict.fromkeys(MACHINES[e.machine].replace("Erg", "") for e in group.efforts))
    start, end = group.start.tz_convert("Europe/London"), group.end.tz_convert("Europe/London")
    elapsed = (group.end - group.start).total_seconds()
    work = sum(e.seconds for e in group.efforts)
    work_label = f"{_duration(work)} work"
    if any(e.duration_is_estimated for e in group.efforts):
        work_label = f"≈{work_label} (includes stroke estimate)"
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
        f"{_duration(elapsed)} elapsed    ·    {work_label}    ·    ≈{_pace(elapsed - work)} rest / transitions",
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


def _heart_rate(axis: Axes, evidence: tuple[Superset, list[HeartRateTrace]]) -> Axes:
    group, traces = evidence
    hr = axis.twinx()
    hr.tick_params(length=0, pad=8, colors=RED)
    for spine in hr.spines.values():
        spine.set_visible(False)
    labeled = set()
    for trace in traces:
        x = (trace.samples.index - group.start).total_seconds() / 60
        source = "Concept2" if trace.source == "concept2" else "Apple Watch"
        hr.plot(
            x,
            _display_heart_rate(trace),
            color=RED,
            linewidth=2,
            linestyle="-" if trace.source == "concept2" else "--",
            alpha=0.85,
            label=f"Heart rate ({source})" if source not in labeled else None,
        )
        labeled.add(source)
    hr.set_ylabel("Heart rate (bpm)", color=RED, weight="bold", labelpad=15)
    hr.yaxis.set_major_locator(MultipleLocator(20))
    return hr


def _timeline_notes(figure: Figure, traces: list[HeartRateTrace], group: Superset) -> None:
    duration_is_estimated = any(effort.duration_is_estimated for effort in group.efforts)
    figure.text(
        0.085,
        0.065,
        "Shaded gaps = estimated rest / transitions. Finish times may have minute precision; starts are inferred from "
        + ("stroke-estimated durations." if duration_is_estimated else "exact effort durations."),
        color=MUTED,
        fontsize=10,
    )
    figure.text(
        0.085,
        0.032,
        "Pace: BikeErg /km; SkiErg and RowErg /500 m. Lines use a 30-second moving median."
        + (
            " Concept2 HR: 30-second moving mean of stroke samples."
            if any(t.source == "concept2" for t in traces)
            else ""
        )
        + (
            " Apple Watch HR: minute averages"
            + (", including rest." if len(traces) == 1 and traces[0].set_index is None else ".")
            if any(t.source == "apple_health" for t in traces)
            else ""
        ),
        color=MUTED,
        fontsize=10,
    )
    figure.text(
        0.085,
        0.008,
        "HR statistics exclude rest by sample timestamp. Apple Watch minute summaries can straddle effort boundaries.",
        color=MUTED,
        fontsize=9,
    )
