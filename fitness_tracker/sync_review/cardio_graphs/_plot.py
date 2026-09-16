"""Render consistent, headless heart-rate figures from reviewed minute aggregates."""

from io import BytesIO
from typing import Any

import pandas as pd
from matplotlib.figure import Figure


def render_graph(samples: pd.DataFrame, summary: dict[str, Any]) -> bytes:
    """Render statistics and estimation context on the graph itself.

    Args:
        samples (pd.DataFrame): UTC-indexed minute heart-rate aggregates.
        summary (dict[str, Any]): Title, interval and mean/maximum statistics.

    Returns:
        bytes: PNG suitable for True Coach attachments.
    """
    start, end = pd.Timestamp(summary["start"]), pd.Timestamp(summary["end"])
    x = (samples.index - start).total_seconds() / 60
    mean, maximum = summary["mean_bpm"], summary["max_bpm"]
    figure = Figure(figsize=(10, 5.3), layout="constrained")
    axes = figure.subplots()
    axes.fill_between(
        x, samples["min"], samples["max"], color="#76b5de", alpha=0.3, label="Minute min-max"
    )
    axes.plot(x, samples["mean"], "-o", color="#166798", markersize=4, label="Minute average")
    axes.axhline(mean, color="#25834a", linestyle="--", label=f"Mean: {mean:.1f} bpm")
    axes.axhline(maximum, color="#b65335", linestyle=":", label=f"Max: {maximum:.0f} bpm")
    axes.set(
        xlim=(0, (end - start).total_seconds() / 60),
        xlabel="Minutes from estimated exercise start",
        ylabel="Heart rate (bpm)",
    )
    axes.grid(alpha=0.2)
    axes.legend(loc="best", fontsize=9)
    local_start, local_end = start.tz_convert("Europe/London"), end.tz_convert("Europe/London")
    minutes, seconds = divmod(int((end - start).total_seconds()), 60)
    axes.set_title(
        f"{summary['title']} | {local_start:%d %B %Y}\n"
        f"{local_start:%H:%M:%S %Z} to {local_end:%H:%M:%S %Z} · {minutes}:{seconds:02d}\n"
        f"Mean {mean:.1f} bpm   |   Max {maximum:.0f} bpm",
        loc="left",
        weight="bold",
    )
    figure.supxlabel(
        "Apple Health minute aggregates: mean of minute averages; maximum of minute maxima.\n"
        "Start = Hevy completion minus duration. Boundary minutes may include adjacent activity.",
        fontsize=9,
    )
    image = BytesIO()
    figure.savefig(image, format="png", dpi=180)
    return image.getvalue()
