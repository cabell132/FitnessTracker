"""Cardio graph evidence, timezone alignment and conservative missing-data behavior."""

from copy import deepcopy
from datetime import UTC, date, datetime
from io import BytesIO

import pytest
from matplotlib import colors
from matplotlib.figure import Figure
from PIL import Image

import fitness_tracker.sync
from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder

HEADER = "Date/Time,Heart Rate [Avg] (count/min),Heart Rate [Min] (count/min),Heart Rate [Max] (count/min)\n"
CSV = (
    HEADER
    + "2026-09-08 07:01:00,120,110,130\n2026-09-08 07:02:00,140,125,160\n2026-09-08 07:03:00,130,120,150\n"
).encode()


def plan():
    return {
        "workout": {
            "hevy_workout_id": "workout",
            "start_time": datetime(2026, 9, 8, 5, tzinfo=UTC).timestamp(),
            "end_time": datetime(2026, 9, 8, 8, tzinfo=UTC).timestamp(),
        },
        "items": [
            {
                "hevy_workout_item_id": 10,
                "name": "Cycling",
                "formatter": "distance_duration",
                "sets": [
                    {
                        "index": 0,
                        "source_set_id": "one",
                        "completed_at": "2026-09-08T06:03:20+00:00",
                        "duration_seconds": 180,
                        "distance_meters": 2000,
                    }
                ],
            }
        ],
    }


def test_graph_uses_completion_minus_duration_and_london_csv_time(tmp_path):
    calls = []

    def read_day(day):
        calls.append(day)
        return CSV

    source = plan()
    before = deepcopy(source)
    builder = CardioGraphBuilder(read_day)
    review = builder.build(source, tmp_path)
    (graph,) = review["graphs"]
    assert review["skipped"] == []
    assert calls == [date(2026, 9, 8)]
    assert graph["start"] == "2026-09-08T06:00:20+00:00"
    assert graph["mean_bpm"] == 130
    assert graph["max_bpm"] == 160
    Image.open(BytesIO((tmp_path / graph["file"]).read_bytes())).verify()
    assert builder.build(source, tmp_path)["graphs"][0]["file"] == graph["file"]
    assert source == before  # Graph generation never adds prose to performed results.


@pytest.mark.parametrize(
    "change",
    [
        {"completed_at": None},
        {"duration_seconds": -1},
        {"duration_seconds": float("nan")},
        {"duration_seconds": 999999},
        {"distance_meters": 0},
        {"completed_at": "2026-09-08T09:00:00+00:00"},
        {"completed_at": "2026-09-08T05:01:00+00:00"},
    ],
)
def test_invalid_intervals_are_skipped_before_reading_health(change, tmp_path):
    source = plan()
    source["items"][0]["sets"][0].update(change)

    def never_read(day):
        pytest.fail("Invalid interval must not read health data")

    review = CardioGraphBuilder(never_read).build(source, tmp_path)
    assert not review["graphs"]
    assert len(review["skipped"]) == 1


@pytest.mark.parametrize(
    "data",
    [
        None,
        HEADER.encode(),
        CSV.replace(b"07:02:00,140", b"07:02:00,nan"),
        CSV.replace(b"07:02:00", b"07:01:00"),
        CSV.replace(b",125,160", b",180,160"),
    ],
)
def test_missing_or_invalid_minutes_do_not_produce_a_misleading_graph(data, tmp_path):
    review = CardioGraphBuilder(lambda day: data).build(plan(), tmp_path)
    assert review["graphs"] == []
    assert "coverage" in review["skipped"][0]["reason"]


def test_repeated_cardio_sets_get_distinct_files_and_share_one_export_read(tmp_path):
    source = plan()
    repeat = deepcopy(source["items"][0])
    repeat["hevy_workout_item_id"] = 11
    repeat["sets"][0]["source_set_id"] = "two"
    source["items"].append(repeat)
    calls = []

    def read(day):
        calls.append(day)
        return CSV

    graphs = CardioGraphBuilder(read).build(source, tmp_path)["graphs"]
    assert len({g["file"] for g in graphs}) == 2
    assert len(calls) == 1


def test_cross_midnight_reads_both_local_dates(tmp_path):
    source = plan()
    source["workout"].update(
        start_time=datetime(2026, 9, 7, 22, tzinfo=UTC).timestamp(),
        end_time=datetime(2026, 9, 8, 1, tzinfo=UTC).timestamp(),
    )
    source["items"][0]["sets"][0]["completed_at"] = "2026-09-07T23:01:20Z"
    exports = {
        date(2026, 9, 7): (HEADER + "2026-09-07 23:59:00,120,110,130\n").encode(),
        date(2026, 9, 8): (
            HEADER + "2026-09-08 00:00:00,140,125,160\n2026-09-08 00:01:00,130,120,150\n"
        ).encode(),
    }
    (graph,) = CardioGraphBuilder(exports.__getitem__).build(source, tmp_path)["graphs"]
    assert graph["mean_bpm"] == 130


def test_duration_only_holds_are_not_treated_as_cardio(tmp_path):
    source = plan()
    source["items"][0]["formatter"] = "duration"

    def never_read(day):
        pytest.fail("Hold must not read cardio evidence")

    assert CardioGraphBuilder(never_read).build(source, tmp_path) == {"graphs": [], "skipped": []}


def test_apple_watch_only_heart_rate_chart_uses_red_lines(tmp_path, monkeypatch):
    figures = []
    original = Figure.savefig

    def capture(figure, *args, **kwargs):
        figures.append(figure)
        return original(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    CardioGraphBuilder(lambda _: CSV).build(plan(), tmp_path)
    for line in figures[0].axes[0].lines:
        red, green, blue = colors.to_rgb(line.get_color())
        assert red > green * 1.3
        assert red > blue * 1.1
