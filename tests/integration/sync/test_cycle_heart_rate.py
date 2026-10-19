"""BikeErg comparisons align minute heart rate to authoritative effort timing."""

from dataclasses import replace

import pandas as pd
import pytest
from matplotlib import colors
from matplotlib.figure import Figure

from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder
from tests.integration.sync.test_recorded_cardio_graphs import health


@pytest.fixture
def single_bike(recordings, request):
    recordings.efforts[0].samples["distance"] = (
        [10, 200, 1000] if getattr(request, "param", True) else float("nan")
    )
    item = {**recordings.plan["items"][0], "sets": [{"index": 0}], "superset_id": None}
    return replace(
        recordings,
        plan={**recordings.plan, "items": [item]},
        efforts=recordings.efforts[:1],
        linked_item_ids={1},
    )


@pytest.mark.parametrize("single_bike", [True, False], indirect=True)
def test_hr_overlay_uses_recorded_distance_or_elapsed_seconds(single_bike, tmp_path, monkeypatch):
    figures = []
    original = Figure.savefig

    def capture(figure, *args, **kwargs):
        figures.append(figure)
        return original(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    distance = single_bike.efforts[0].samples.distance.notna().all()
    result = CardioGraphBuilder(lambda _: health(single_bike)).build_recordings(
        single_bike, tmp_path
    )
    assert result["skipped"] == []
    pace, hr = figures[0].axes
    assert pace.yaxis_inverted()
    assert not hr.yaxis_inverted()
    assert hr.yaxis.get_label_position() == "right"
    assert hr.get_ylabel() == "Heart rate (bpm)"
    assert hr.lines[0].get_linestyle() == "--"
    assert hr.lines[0].get_xdata().tolist() == ([0, 200, 1000] if distance else [0, 60, 120])
    assert hr.lines[0].get_ydata().tolist() == [150, 150, 150]
    (summary,) = result["graphs"][0]["heart_rate"]
    assert {k: v for k, v in summary.items() if k != "file"} == {
        "set_index": 0,
        "source": "apple_health",
        "mean_bpm": 150,
        "max_bpm": 173,
        "sample_count": 3,
    }
    assert len(pd.read_csv(tmp_path / summary["file"])) == 3


def test_comparison_hr_excludes_rest_between_sets(recordings, tmp_path):
    result = CardioGraphBuilder(lambda _: health(recordings)).build_recordings(recordings, tmp_path)
    bike = result["graphs"][0]
    assert [s["set_index"] for s in bike["heart_rate"]] == [0, 1, 2]
    assert all(s["max_bpm"] == 173 and s["mean_bpm"] == 150 for s in bike["heart_rate"])
    assert all(
        all(rate["source"] == "apple_health" for rate in graph["heart_rate"])
        for graph in result["graphs"][1:3]
    )


def test_missing_hr_keeps_the_cycle_pace_chart_with_explicit_omission(single_bike, tmp_path):
    result = CardioGraphBuilder(lambda _: None).build_recordings(single_bike, tmp_path)
    assert len(result["graphs"]) == 1
    assert result["graphs"][0]["heart_rate"] == []
    assert "Heart rate omitted" in result["skipped"][0]["reason"]


def test_cycle_hr_auth_failure_is_not_treated_as_missing_coverage(single_bike, tmp_path):
    def unavailable(_):
        msg = "Authentication failed"
        raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="Authentication failed"):
        CardioGraphBuilder(unavailable).build_recordings(single_bike, tmp_path)


def test_concept2_stroke_hr_takes_priority_and_uses_recorded_distance(
    single_bike, tmp_path, monkeypatch
):
    figures = []
    original = Figure.savefig

    def capture(figure, *args, **kwargs):
        figures.append(figure)
        return original(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    single_bike.efforts[0].samples["hr"] = [125, 145, 165]
    result = CardioGraphBuilder(
        lambda _: pytest.fail("Apple Watch should not be read")
    ).build_recordings(single_bike, tmp_path)
    summary = result["graphs"][0]["heart_rate"][0]
    assert (summary["source"], summary["mean_bpm"], summary["max_bpm"]) == ("concept2", 145, 165)
    _, hr = figures[0].axes
    assert hr.lines[0].get_linestyle() == "-"
    assert hr.lines[0].get_xdata().tolist() == [10, 200, 1000]
    assert hr.lines[0].get_ydata().tolist() == [125, 145, 165]
    assert "Concept2" in " ".join(text.get_text() for text in figures[0].texts)
    assert pd.read_csv(tmp_path / summary["file"])["source"].unique().tolist() == ["concept2"]


@pytest.mark.parametrize("values", [[0, 0, 0], [133, 133, 133], [120, None, 140]])
def test_unusable_concept2_hr_falls_back_to_apple_watch(single_bike, tmp_path, values):
    single_bike.efforts[0].samples["hr"] = values
    result = CardioGraphBuilder(lambda _: health(single_bike)).build_recordings(
        single_bike, tmp_path
    )
    assert result["graphs"][0]["heart_rate"][0]["source"] == "apple_health"


def test_comparison_uses_distinct_red_hr_lines_and_smooths_display_only(
    recordings, tmp_path, monkeypatch
):
    figures = []
    original = Figure.savefig

    def capture(figure, *args, **kwargs):
        figures.append(figure)
        return original(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    item = {
        **recordings.plan["items"][0],
        "sets": [{"index": 0}, {"index": 1}],
        "superset_id": None,
    }
    review = replace(
        recordings,
        plan={**recordings.plan, "items": [item]},
        efforts=recordings.efforts[:2],
        linked_item_ids={1},
    )
    for number, effort in enumerate(review.efforts):
        effort.samples = pd.DataFrame(
            {
                "seconds": range(0, 35, 5),
                "distance": range(0, 350, 50),
                "smooth": [120] * 7,
                "hr": [120 + number * 10] * 3 + [170 + number * 10] + [120 + number * 10] * 3,
            }
        )

    result = CardioGraphBuilder(
        lambda _: pytest.fail("Concept2 HR should be used")
    ).build_recordings(review, tmp_path)
    _, hr = figures[0].axes
    line_colors = [colors.to_rgb(line.get_color()) for line in hr.lines]
    assert len(set(line_colors)) == 2
    assert all(red > green * 1.3 and red > blue * 1.1 for red, green, blue in line_colors)
    assert 120 < hr.lines[0].get_ydata()[3] < 170
    assert result["graphs"][0]["heart_rate"][0]["max_bpm"] == 170
