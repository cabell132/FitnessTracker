"""Detailed continuous BikeErg review with an optional reviewed Apple Health overlay."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MaxNLocator
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.transforms import Bbox
import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, TypeAdapter

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.concept2.types import NonnegativeInt, PositiveInt


class _Sample(BaseModel):
    t: NonnegativeInt
    d: NonnegativeInt
    p: NonnegativeInt
    spm: NonnegativeInt


class _Split(BaseModel):
    distance: PositiveInt
    time: PositiveInt
    stroke_rate: NonnegativeInt | None = None


class _Target(BaseModel):
    pace: NonnegativeInt | None = None


class _Workout(BaseModel):
    splits: list[_Split] = Field(min_length=1, max_length=10)
    targets: _Target = Field(default_factory=_Target)


class _BikeResult(BaseModel):
    id: PositiveInt
    distance: PositiveInt
    time: PositiveInt
    stroke_rate: PositiveInt
    drag_factor: NonnegativeInt | None = None
    workout: _Workout


@dataclass(frozen=True)
class HeartRateOverlay:
    """Reviewed minute summaries, aligned to an explicit timezone-aware effort start."""

    samples: pd.DataFrame
    start: datetime

    @classmethod
    def from_csv(cls, path: Path, start: datetime, duration_seconds: float) -> "HeartRateOverlay":
        """Read and validate the CSV produced by the cardio result review.

        Args:
            path (Path): CSV containing timezone-aware minute summaries.
            start (datetime): Reviewed effort start with a timezone.
            duration_seconds (float): Exact Concept2 effort duration.

        Returns:
            HeartRateOverlay: Validated samples and their reviewed alignment.

        Raises:
            ValueError: If the start or minute coverage is invalid.
        """
        if start.tzinfo is None or start.utcoffset() is None:
            msg = "Heart-rate start must include a timezone."
            raise ValueError(msg)
        samples = _heart_rate_samples(path)
        gaps = samples.time.diff().dropna().dt.total_seconds()
        samples["elapsed_minutes"] = (samples.time - pd.Timestamp(start)).dt.total_seconds() / 60
        elapsed = samples.elapsed_minutes
        if (
            not gaps.eq(60).all()
            or not elapsed.between(0, duration_seconds / 60).all()
            or elapsed.iloc[0] > 1
            or duration_seconds / 60 - elapsed.iloc[-1] > 1
        ):
            msg = "Heart-rate minutes must cover the reviewed effort without gaps or duplicates."
            raise ValueError(msg)
        return cls(samples, start)


@dataclass(frozen=True)
class BikeReviewOptions:
    """Optional title and explicit Apple Health alignment for a detailed review."""

    heart_rate_csv: Path | None = None
    heart_rate_start: datetime | None = None
    title: str | None = None


def generate_bike_review(
    document: ResultDocument, output: Path, options: BikeReviewOptions | None = None
) -> Path:
    """Render one continuous BikeErg effort without overwriting an existing image.

    Args:
        document (ResultDocument): One saved Concept2 distance-split result with recorded samples.
        output (Path): New PNG path.
        options (BikeReviewOptions | None): Optional HR CSV, reviewed start and session title.

    Returns:
        Path: The generated PNG.

    Raises:
        ValueError: If units, source structure, split totals or HR coverage are invalid.
    """
    options = options or BikeReviewOptions()
    if output.suffix.lower() != ".png":
        msg = "Detailed reviews require a PNG output."
        raise ValueError(msg)
    result, s = _prepare(document)
    if (options.heart_rate_csv is None) != (options.heart_rate_start is None):
        msg = "Supply both heart-rate CSV and reviewed start, or neither."
        raise ValueError(msg)
    heart_rate = None
    if options.heart_rate_csv is not None and options.heart_rate_start is not None:
        heart_rate = HeartRateOverlay.from_csv(
            options.heart_rate_csv, options.heart_rate_start, result.time / 10
        )
    subtitle = "  •  ".join(
        filter(
            None,
            [
                document.result.date.strftime("%d %B %Y"),
                options.title,
                f"PM5 {document.result.metadata.data.serial_number}"
                if document.result.metadata.data.serial_number
                else None,
            ],
        )
    )
    return _save(_Graph(result, s, heart_rate, subtitle), output)


def _save(graph: "_Graph", output: Path) -> Path:
    with plt.rc_context():
        figure = graph.render()
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as file:
                figure.savefig(file, format="png", dpi=180, facecolor=figure.get_facecolor())
        finally:
            plt.close(figure)
    return output


def _prepare(document: ResultDocument) -> tuple[_BikeResult, pd.DataFrame]:
    if document.result.type != "bike" or document.result.workout_type != "FixedDistanceSplits":
        msg = "Detailed reviews require one continuous BikeErg distance-split result."
        raise ValueError(msg)
    result = _BikeResult.model_validate(document.raw_result)
    if result.time <= 100 or document.raw_strokes is None:
        msg = "Detailed reviews need recorded samples and more than ten seconds of work."
        raise ValueError(msg)
    s = _samples(document, result)
    splits = result.workout.splits
    if sum(sp.distance for sp in splits) != result.distance or abs(
        sum(sp.time for sp in splits) - result.time
    ) > len(splits):
        msg = "Splits must agree with the source total, allowing tenths rounding only."
        raise ValueError(msg)
    return result, s


def _samples(document: ResultDocument, result: _BikeResult) -> pd.DataFrame:
    assert document.raw_strokes is not None
    samples = TypeAdapter(list[_Sample]).validate_python(document.raw_strokes.get("data"))
    if not samples:
        msg = "Detailed reviews need recorded samples."
        raise ValueError(msg)
    s = pd.DataFrame([sample.model_dump() for sample in samples])
    if (
        not s.t.is_monotonic_increasing
        or s.t.duplicated().any()
        or s.t.max() > result.time
        or not s.d.is_monotonic_increasing
        or s.d.max() > result.distance * 10
    ):
        msg = "Recorded sample times/distances must increase within the effort."
        raise ValueError(msg)
    s["seconds"] = s.t / 10
    s["pace_seconds_per_km"] = s.p.replace(0, np.nan) / 10
    s["cadence_rpm"] = s.spm.replace(0, np.nan)
    if s[s.seconds >= 5].pace_seconds_per_km.count() < 2 or s.cadence_rpm.count() < 2:
        msg = "Detailed reviews need usable pace and cadence samples."
        raise ValueError(msg)
    s["pace_median"] = s.pace_seconds_per_km.rolling(15, center=True, min_periods=1).median()
    s["cadence_median"] = s.cadence_rpm.rolling(15, center=True, min_periods=1).median()
    return s


bg, ink, muted, teal, purple = "#f5f7fa", "#263e4b", "#617583", "#087f8c", "#6263ba"
pace_fmt = FuncFormatter(lambda v, _: f"{int(v // 60)}:{int(v % 60):02d}")


def _precise_time(value: float) -> str:
    """Format a duration without losing its tenths.

    Args:
        value (float): Seconds to format.

    Returns:
        str: Minutes and seconds with one decimal place.
    """
    return f"{int(round(value * 10) // 600)}:{(round(value * 10) % 600) / 10:04.1f}"


def _style(axis: Axes) -> None:
    axis.set_facecolor("white")
    axis.grid(axis="y", color="#e3eaf0", lw=0.8)
    axis.set_axisbelow(True)
    axis.tick_params(length=0, pad=7)
    for spine in axis.spines.values():
        spine.set_visible(False)


@dataclass
class _Graph:
    result: _BikeResult
    samples: pd.DataFrame
    heart_rate: HeartRateOverlay | None
    subtitle: str

    def render(self) -> Figure:
        plt.rcParams.update(
            {
                "font.family": "DejaVu Sans",
                "font.size": 10,
                "text.color": ink,
                "axes.labelcolor": muted,
                "xtick.color": muted,
                "ytick.color": muted,
            }
        )
        fig = plt.figure(figsize=(12, 11.5), facecolor=bg)
        gs = fig.add_gridspec(
            3,
            2,
            left=0.085,
            right=0.925,
            top=0.77,
            bottom=0.135,
            hspace=0.65,
            wspace=0.35,
            height_ratios=[1.3, 0.85, 0.95],
            width_ratios=[0.85, 1.6],
        )
        pace, cadence = fig.add_subplot(gs[0, :]), fig.add_subplot(gs[1, :])
        opening, splits = fig.add_subplot(gs[2, 0]), fig.add_subplot(gs[2, 1])
        for axis in (pace, cadence, opening):
            _style(axis)
        self._header(fig)
        self._pace(pace)
        self._cadence(cadence)
        self._time_axis(pace)
        self._time_axis(cadence)
        self._heart(pace)
        self._opening(opening)
        self._splits(splits)
        self._footer(fig)
        return fig

    def _header(self, fig: Figure) -> None:
        result, subtitle = self.result, self.subtitle
        elapsed = result.time / 10
        avg = elapsed / (result.distance / 1000)
        fig.text(0.06, 0.953, "BIKEERG  /  DETAILED SESSION REVIEW", fontsize=22, weight="bold")
        fig.text(0.06, 0.916, subtitle, fontsize=12, color=muted)
        for x, label, value in zip(
            [0.06, 0.30, 0.54, 0.78],
            ["DISTANCE", "EXACT FINISH", "AVERAGE PACE", "CADENCE / DRAG"],
            [
                f"{result.distance / 1000:.2f} km",
                _precise_time(elapsed),
                f"{_precise_time(avg)} /km",
                f"{result.stroke_rate} rpm / {result.drag_factor}",
            ],
            strict=True,
        ):
            fig.text(x, 0.865, label, fontsize=9, weight="bold", color=muted)
            fig.text(x, 0.825, value, fontsize=18, weight="bold")

    def _pace(self, ax: Axes) -> None:
        result, s = self.result, self.samples
        avg = result.time / 10 / (result.distance / 1000)
        # Show the complete opening separately, keeping the main pace detail legible.
        work = s[s.seconds >= 5]
        ax.plot(
            work.seconds / 60,
            work.pace_seconds_per_km,
            color=teal,
            alpha=0.23,
            lw=0.7,
            label="Recorded samples",
        )
        ax.plot(work.seconds / 60, work.pace_median, color=teal, lw=1.6, label="15-sample median")
        ax.axhline(
            avg, color=ink, lw=1.1, ls="--", label=f"Whole-ride average {_precise_time(avg)}"
        )
        if result.workout.targets.pace:
            ax.axhline(
                result.workout.targets.pace / 10,
                color="#bd7e36",
                lw=1.1,
                ls=":",
                label=f"PM target {_precise_time(result.workout.targets.pace / 10)}",
            )
        ax.set_ylim(
            max(132, work.pace_seconds_per_km.max() + 2),
            min(103, work.pace_seconds_per_km.min() - 2),
        )
        ax.yaxis.set_major_formatter(pace_fmt)
        ax.set_ylabel("Pace · min/km\nFaster at top")
        ax.set_title("PACE THROUGH THE RIDE", loc="left", fontweight="bold", pad=15)
        ax.legend(
            loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=4, frameon=False, fontsize=8
        )

    def _cadence(self, cad: Axes) -> None:
        result, s = self.result, self.samples
        cad.plot(s.seconds / 60, s.cadence_rpm, color=purple, alpha=0.23, lw=0.7)
        cad.plot(s.seconds / 60, s.cadence_median, color=purple, lw=1.6)
        cad.axhline(result.stroke_rate, color=ink, lw=1, ls="--")
        cad.set_ylabel("Cadence · rpm")
        cad.set_ylim(min(50, s.cadence_rpm.min() - 2), max(75, s.cadence_rpm.max() + 2))
        cad.set_title("CADENCE", loc="left", fontweight="bold", pad=15)
        cad.set_xlabel("Minutes from the start of the Concept2 effort", labelpad=8)

    def _heart(self, ax: Axes) -> None:
        heart_rate = self.heart_rate
        if heart_rate is None:
            return
        heart = ax.twinx()
        heart.plot(
            heart_rate.samples.elapsed_minutes,
            heart_rate.samples["mean"],
            color="#ce6436",
            lw=2,
            label="HR minute mean",
        )
        heart.fill_between(
            heart_rate.samples.elapsed_minutes,
            heart_rate.samples["min"],
            heart_rate.samples["max"],
            color="#ce6436",
            alpha=0.13,
            label="Minute min-max",
        )
        heart.set_ylim(
            min(110, heart_rate.samples["min"].min() - 5),
            max(180, heart_rate.samples["max"].max() + 5),
        )
        heart.set_ylabel("Heart rate · bpm", color="#b04d26", labelpad=10)
        heart.tick_params(axis="y", colors="#b04d26", length=0, pad=7)
        for spine in heart.spines.values():
            spine.set_visible(False)
        hr_mean = heart_rate.samples["mean"].mean()
        hr_max = heart_rate.samples["max"].max()
        ax.set_title("PACE + HEART RATE", loc="left", fontweight="bold", pad=15)
        ax.text(
            1,
            1.07,
            f"HEART RATE  |  Mean {hr_mean:.1f} bpm  ·  Max {hr_max:.0f} bpm",
            transform=ax.transAxes,
            ha="right",
            fontsize=10,
            color="#b04d26",
            weight="bold",
        )

    def _time_axis(self, a: Axes) -> None:
        elapsed, splits = self.result.time / 10, self.result.workout.splits
        a.set_xlim(0, elapsed / 60)
        a.xaxis.set_major_locator(MaxNLocator(nbins=11, steps=[1, 2, 5, 10]))
        for t in np.cumsum([x.time / 10 for x in splits])[:-1]:
            a.axvline(t / 60, color=muted, lw=0.7, alpha=0.22)

    def _opening(self, start: Axes) -> None:
        s = self.samples
        opening = s[s.seconds <= 10]
        start.plot(
            opening.seconds,
            opening.pace_seconds_per_km,
            color=teal,
            marker="o",
            markersize=3,
            lw=1.5,
        )
        start.set_ylim(
            max(205, opening.pace_seconds_per_km.max() + 5),
            min(100, opening.pace_seconds_per_km.min() - 5),
        )
        start.set_xlim(0, 10)
        start.yaxis.set_major_formatter(pace_fmt)
        start.set_title("OPENING 10 SECONDS", loc="left", fontweight="bold", pad=15, fontsize=10)
        start.set_xlabel("Seconds")
        start.set_ylabel("Pace · min/km")

    def _splits(self, table_ax: Axes) -> None:
        splits = self.result.workout.splits
        table_ax.axis("off")
        table_ax.set_title(
            "SPLITS  /  ONE CONTINUOUS EFFORT", loc="left", fontweight="bold", pad=15, fontsize=10
        )
        rows = []
        distance = 0
        for sp in splits:
            duration = sp.time / 10
            pace = duration / (sp.distance / 1000)
            rows.append(
                [
                    f"{distance / 1000:g}-{(distance + sp.distance) / 1000:g} km",
                    _precise_time(duration),
                    _precise_time(pace),
                    str(sp.stroke_rate or "—"),
                ]
            )
            distance += sp.distance
        tab = table_ax.table(
            cellText=rows,
            colLabels=["Distance", "Time", "Pace /km", "rpm"],
            cellLoc="left",
            colLoc="left",
            bbox=Bbox.from_bounds(0, 0, 1, 1),
        )
        tab.auto_set_font_size(value=False)
        tab.set_fontsize(10)
        for (row, _col), cell in tab.get_celld().items():
            cell.set_edgecolor(bg)
            cell.set_facecolor("#e6edf2" if row == 0 else ("white" if row % 2 else "#edf2f6"))
            cell.PAD = 0.12
            cell.set_text_props(color=ink, weight="bold" if row == 0 else "normal")

    def _footer(self, fig: Figure) -> None:
        result, heart_rate = self.result, self.heart_rate
        splits, elapsed = result.workout.splits, result.time / 10
        hr_note, alignment_note = (
            "Heart-rate overlay not supplied.",
            "Concept2 pace and cadence only.",
        )
        if heart_rate is not None:
            hr_note = f"Orange: Apple Health minute means + min-max band. Mean = average of {len(heart_rate.samples)} minute means; max = highest minute maximum."
            alignment_note = f"HR alignment is approximate: reviewed start {heart_rate.start.isoformat()}. Boundary minutes may include adjacent activity."
        fig.text(
            0.06,
            0.088,
            "Pace/cadence: 15-sample median over pale raw readings. Opening 5 s in the small panel only; zero readings omitted.",
            fontsize=8.5,
            color=muted,
        )
        fig.text(0.06, 0.065, hr_note, fontsize=8.5, color=muted)
        fig.text(0.06, 0.044, alignment_note, fontsize=8.5, color=muted)
        fig.text(
            0.06,
            0.023,
            f"Split total {_precise_time(sum(sp.time for sp in splits) / 10)}; authoritative finish {_precise_time(elapsed)}. Concept2 result {result.id}.",
            fontsize=8.5,
            color=muted,
        )


def _heart_rate_samples(path: Path) -> pd.DataFrame:
    samples = pd.read_csv(path)
    if not {"time", "min", "max", "mean"}.issubset(samples.columns) or len(samples) < 2:
        msg = "Heart-rate CSV needs time/min/max/mean and at least two minutes."
        raise ValueError(msg)
    times = [datetime.fromisoformat(str(value)) for value in samples.time]
    if any(value.tzinfo is None or value.utcoffset() is None for value in times):
        msg = "Heart-rate sample times must include a timezone."
        raise ValueError(msg)
    samples["time"] = pd.to_datetime(times, utc=True)
    values = samples[["min", "max", "mean"]].apply(pd.to_numeric, errors="raise")
    if not np.isfinite(values.to_numpy()).all() or (values <= 0).any().any():
        msg = "Heart-rate values must be finite and positive."
        raise ValueError(msg)
    if not ((values["min"] <= values["mean"]) & (values["mean"] <= values["max"])).all():
        msg = "Heart-rate means must lie within each minute's min/max."
        raise ValueError(msg)
    samples[["min", "max", "mean"]] = values
    return samples
