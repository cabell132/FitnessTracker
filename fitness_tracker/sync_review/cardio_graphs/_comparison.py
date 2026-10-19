"""Distance-aligned Set comparisons with optional heart-rate overlays."""

from math import ceil

import numpy as np
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MultipleLocator

from fitness_tracker.sync_review.cardio_graphs._recordings import (
    MACHINES,
    HeartRateTrace,
    RecordedEffort,
)
from fitness_tracker.sync_review.cardio_graphs._chart_style import (
    BG,
    MUTED,
    RED,
    COLORS,
    HR_COLORS,
    _duration,
    _effort_duration,
    _pace,
    _style,
    _png,
    _display_heart_rate,
)


def render_comparison(
    efforts: list[RecordedEffort], heart_rates: dict[int, HeartRateTrace] | None = None
) -> bytes:
    """Overlay Sets by distance, falling back to elapsed time if distances are absent.

    Args:
        efforts (list[RecordedEffort]): Nonempty same-machine recordings in Set order.
        heart_rates (dict[int, HeartRateTrace] | None): HR samples keyed by Set index.

    Returns:
        bytes: PNG with recorded or estimated durations and average paces.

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
    figure.subplots_adjust(
        left=0.08, right=0.90 if heart_rates else 0.95, bottom=0.22 + 0.04 * rows, top=0.79
    )
    _comparison_lines(axis, efforts)
    if heart_rates:
        _comparison_heart_rate(axis, efforts, heart_rates)
    _comparison_stats(figure, efforts, heart_rates)
    figure.text(
        0.08,
        0.025,
        "Pace: 30-second moving median; "
        + (
            "averages use recorded distance and duration, with stroke estimates where marked."
            if any(e.duration_is_estimated for e in efforts)
            else "averages use exact Concept2 measurements."
        )
        + _comparison_notes(heart_rates),
        color=MUTED,
        fontsize=9,
    )
    return _png(figure)


def _comparison_notes(heart_rates: dict[int, HeartRateTrace] | None) -> str:
    sources = {trace.source for trace in (heart_rates or {}).values()}
    notes = []
    if "concept2" in sources:
        notes.append(
            "Concept2 HR: 30-second moving mean of stroke samples; statistics use raw readings."
        )
    if "apple_health" in sources:
        notes.append(
            "Apple Watch HR: minute averages; boundary minutes may include adjacent activity."
        )
    return "\n" + " ".join(notes) if notes else ""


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


def _comparison_stats(
    figure: Figure, efforts: list[RecordedEffort], heart_rates: dict[int, HeartRateTrace] | None
) -> None:
    for number, effort in enumerate(efforts):
        x, y = 0.08 + (number % 3) * 0.30, 0.105 + 0.075 * ((len(efforts) - 1) // 3 - number // 3)
        figure.text(
            x,
            y + 0.026,
            f"SET {effort.index + 1}  ·  {effort.distance:,} m"
            + (" · estimated" if effort.duration_is_estimated else ""),
            color=COLORS[number % len(COLORS)],
            weight="bold",
            fontsize=10,
        )
        figure.text(
            x,
            y,
            f"{_effort_duration(effort)}  ·  {_duration(effort.average)} {effort.unit} avg",
            fontsize=11,
        )
        if heart_rates is not None:
            trace = heart_rates.get(effort.index)
            text = (
                "Heart rate unavailable"
                if trace is None
                else (
                    f"HR mean {trace.samples['mean'].mean():.0f} · max {trace.samples['max'].max():.0f} bpm ({'Concept2' if trace.source == 'concept2' else 'Apple Watch'})"
                )
            )
            figure.text(x, y - 0.027, text, color=RED, fontsize=10)


def _comparison_heart_rate(
    axis: Axes, efforts: list[RecordedEffort], heart_rates: dict[int, HeartRateTrace]
) -> None:
    hr = axis.twinx()
    hr.tick_params(length=0, pad=8, colors=RED)
    for spine in hr.spines.values():
        spine.set_visible(False)
    distance = all(e.samples.distance.notna().all() for e in efforts)
    for number, effort in enumerate(efforts):
        trace = heart_rates.get(effort.index)
        if trace is None:
            continue
        samples = trace.samples
        if trace.source == "concept2":
            seconds = effort.samples.seconds.to_numpy()
        else:
            assert effort.interval is not None
            seconds = (samples.index - effort.interval[0]).total_seconds().to_numpy()
        anchors = effort.samples.loc[
            effort.samples.seconds.gt(0) & effort.samples.seconds.lt(effort.seconds)
        ]
        x = (
            effort.samples.distance.to_numpy()
            if distance and trace.source == "concept2"
            else np.interp(
                seconds,
                [0, *anchors.seconds, effort.seconds],
                [0, *anchors.distance, effort.distance],
            )
            if distance
            else seconds
        )
        hr.plot(
            x,
            _display_heart_rate(trace),
            linestyle="-" if trace.source == "concept2" else "--",
            linewidth=1.8,
            alpha=0.85,
            color=HR_COLORS[number % len(HR_COLORS)],
            label=f"Set {effort.index + 1} HR",
        )
    hr.set_ylabel("Heart rate (bpm)", color=RED, weight="bold", labelpad=12)
    hr.yaxis.set_major_locator(MultipleLocator(20))
    hr.legend(loc="lower right", ncol=min(len(heart_rates), 3), fontsize=9)
