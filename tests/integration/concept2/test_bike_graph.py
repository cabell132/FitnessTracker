"""Detailed BikeErg reviews preserve units and make HR evidence explicit."""

from datetime import UTC, datetime
import json

from matplotlib.figure import Figure
from PIL import Image
import pytest

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.cli import main
from fitness_tracker.sync.concept2_tracker.bike_graph import BikeReviewOptions, generate_bike_review


@pytest.fixture
def bike(payload):
    result = dict(
        payload,
        type="bike",
        distance=2000,
        time=2400,
        stroke_rate=61,
        drag_factor=165,
        workout={
            "splits": [
                {"distance": 1000, "time": 1199, "stroke_rate": 60},
                {"distance": 1000, "time": 1201, "stroke_rate": 62},
            ]
        },
    )
    samples = [
        {"t": t, "d": t * 8, "p": 1200, "spm": 61} for t in (20, 40, 60, 100, 600, 1200, 1800, 2399)
    ]
    return ResultDocument.parse(result, {"data": samples})


@pytest.fixture
def heart_csv(tmp_path):
    path = tmp_path / "heart.csv"
    path.write_text(
        "time,min,max,mean\n"
        "2026-09-12T06:00:00+00:00,110,130,120\n"
        "2026-09-12T06:01:00+00:00,130,150,140\n"
        "2026-09-12T06:02:00+00:00,150,170,160\n"
        "2026-09-12T06:03:00+00:00,170,190,180\n"
    )
    return path


def test_cli_detailed_graph_uses_bike_units_and_hr_mean_max(bike, heart_csv, monkeypatch):
    captured = []
    save = Figure.savefig

    def capture(figure, *args, **kwargs):
        pace = next(axis for axis in figure.axes if axis.get_ylabel().startswith("Pace ·"))
        hr = next(axis for axis in figure.axes if axis.get_ylabel() == "Heart rate · bpm")
        captured.append(
            {
                "labels": [t.get_text() for t in figure.texts] + [t.get_text() for t in pace.texts],
                "pace": list(pace.lines[0].get_ydata()),
                "hr": list(hr.lines[0].get_ydata()),
                "shared": hr.get_shared_x_axes().joined(hr, pace),
                "hr_limits": hr.get_ylim(),
            }
        )
        return save(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    source = heart_csv.parent / "source.json"
    source.write_text(
        json.dumps([{"raw_result": bike.raw_result, "raw_strokes": bike.raw_strokes}])
    )
    output = heart_csv.parent / "review.png"
    assert (
        main(
            [
                "concept2",
                "graph",
                "--input",
                str(source),
                "--output",
                str(output),
                "--style",
                "detailed-bike",
                "--heart-rate-csv",
                str(heart_csv),
                "--heart-rate-start",
                "2026-09-12T06:00:00+00:00",
            ]
        )
        == 0
    )
    with Image.open(output) as image:
        assert image.format == "PNG"
        assert image.width >= 1600
    assert captured[0]["shared"]
    assert set(captured[0]["pace"]) == {120}  # /km, not halved to rowing's /500m.
    assert captured[0]["hr"] == [120, 140, 160, 180]
    assert captured[0]["hr_limits"][1] >= 190
    assert "2.00 km" in captured[0]["labels"]
    assert any(
        "Mean 150.0 bpm" in label and "Max 190 bpm" in label for label in captured[0]["labels"]
    )


@pytest.mark.parametrize("change", ["duplicate", "gap", "nan", "bounds", "naive", "wrong-day"])
def test_invalid_hr_never_writes_a_png(bike, heart_csv, change):
    tmp_path = heart_csv.parent
    content = heart_csv.read_text()
    if change == "duplicate":
        content = content.replace("06:01:00", "06:00:00")
    elif change == "gap":
        content = content.replace("06:03:00", "06:04:00")
    elif change == "nan":
        content = content.replace("110,130,120", "110,130,nan")
    elif change == "bounds":
        content = content.replace("110,130,120", "110,130,200")
    elif change == "naive":
        content = content.replace("+00:00", "")
    else:
        content = content.replace("2026-09-12", "2026-09-13")
    heart_csv.write_text(content)
    output = tmp_path / "invalid.png"
    with pytest.raises(ValueError, match="Heart-rate"):
        generate_bike_review(
            bike, output, BikeReviewOptions(heart_csv, datetime(2026, 9, 12, 6, tzinfo=UTC))
        )
    assert not output.exists()


def test_no_hr_and_existing_output_are_supported(tmp_path, bike):
    output = tmp_path / "review.png"
    generate_bike_review(bike, output)
    content = output.read_bytes()
    with pytest.raises(FileExistsError):
        generate_bike_review(bike, output)
    assert output.read_bytes() == content


@pytest.mark.parametrize(
    "changes",
    [
        {"type": "rower"},
        {"workout_type": "FixedDistanceInterval"},
        {"distance": 25000},
        {"time": 100},
    ],
)
def test_wrong_machine_or_inconsistent_effort_is_rejected(tmp_path, bike, changes):
    document = ResultDocument.parse(dict(bike.raw_result, **changes), bike.raw_strokes)
    with pytest.raises(ValueError, match=r"Detailed reviews|Splits"):
        generate_bike_review(document, tmp_path / "invalid.png")
    assert not (tmp_path / "invalid.png").exists()
