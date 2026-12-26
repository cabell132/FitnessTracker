"""Repeated recordings produce comparable curves and complete, rest-aware timelines."""

from datetime import date
from io import BytesIO

import pandas as pd
import pytest
from matplotlib.figure import Figure
from PIL import Image

from fitness_tracker.sync_review.cardio_graphs import CardioGraphBuilder
from fitness_tracker.sync_review.cardio_graphs._charts import render_superset
from fitness_tracker.sync_review.cardio_graphs._recordings import (
    HeartRateTrace,
    Superset,
)
from tests.integration.sync.test_cardio_graphs import HEADER


def health(recordings):
    group = Superset(recordings.efforts)
    lines = [HEADER]
    for timestamp in pd.date_range(group.start, group.end, freq="min"):
        active = any(
            start <= timestamp <= end for start, end in (group.interval(e) for e in group.efforts)
        )
        values = "150,140,173" if active else "220,210,240"
        lines.append(f"{timestamp.tz_convert('Europe/London'):%Y-%m-%d %H:%M:%S},{values}\n")
    return "".join(lines).encode()


def test_nine_sets_become_four_deterministic_graphs_with_rest_excluded(recordings, tmp_path):
    calls = []

    def read_day(day):
        calls.append(day)
        return health(recordings)

    builder = CardioGraphBuilder(read_day)
    result = builder.build_recordings(recordings, tmp_path)
    assert result["skipped"] == []
    assert calls == [date(2026, 9, 8)]
    assert [g["kind"] for g in result["graphs"]] == ["concept2_comparison"] * 3 + [
        "concept2_superset"
    ]
    timeline = result["graphs"][-1]
    assert timeline["active_heart_rate"] == {"mean_bpm": 150, "max_bpm": 173, "sample_count": 27}
    assert (timeline["work_seconds"], timeline["rest_seconds"]) == (1080, 960)
    assert timeline["source_hevy_workout_item_ids"] == [1, 2, 3]
    for graph in result["graphs"]:
        Image.open(BytesIO((tmp_path / graph["file"]).read_bytes())).verify()
    assert builder.build_recordings(recordings, tmp_path) == result


def test_single_axis_native_paces_and_right_hand_hr(recordings, monkeypatch):
    figures = []
    original = Figure.savefig

    def capture(figure, *args, **kwargs):
        figures.append(figure)
        return original(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    group = Superset(recordings.efforts)
    samples = pd.DataFrame(
        {"mean": [150, 160], "min": [145, 155], "max": [155, 173]}, index=[group.start, group.end]
    )
    render_superset(group, [HeartRateTrace(samples, "apple_health")])
    pace, hr = figures[0].axes
    assert hr.yaxis.get_label_position() == "right"
    assert pace.yaxis_inverted()
    assert pace.get_legend_handles_labels()[1] == [
        "BikeErg (/km)",
        "SkiErg (/500 m)",
        "RowErg (/500 m)",
    ]
    curves = pace.lines[::2]  # Each pace curve is followed by its effort label bar.
    assert len(curves) == 9
    assert all(set(line.get_ydata()) == {120} for line in curves)


@pytest.mark.parametrize("problem", ["missing", "overlap", "timing", "unsupported"])
def test_incomplete_supersets_never_invent_rest(recordings, tmp_path, problem):
    if problem == "missing":
        recordings.efforts.pop()
    elif problem == "overlap":
        recordings.efforts[1].interval = recordings.efforts[0].interval
    elif problem == "timing":
        recordings.efforts[1].interval = None
    else:
        recordings.plan["items"].append(
            {
                "hevy_workout_item_id": 4,
                "superset_id": 1,
                "formatter": "duration",
                "sets": [{"index": 0}],
            }
        )
    # Valid BikeErg comparisons can still load HR when the full timeline is incomplete.
    result = CardioGraphBuilder(lambda _: None).build_recordings(recordings, tmp_path)
    assert all(g["kind"] == "concept2_comparison" for g in result["graphs"])
    assert any(g["kind"] == "concept2_superset" for g in result["skipped"])


def test_missing_hr_keeps_pace_timeline_and_reports_omission(recordings, tmp_path):
    result = CardioGraphBuilder(lambda _: None).build_recordings(recordings, tmp_path)
    assert len(result["graphs"]) == 4
    assert "active_heart_rate" not in result["graphs"][-1]
    assert "coverage" in result["skipped"][0]["reason"]


def test_authentication_failures_are_not_missing_health_data(recordings, tmp_path):
    def unavailable(_):
        msg = "Authentication failed"
        raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="Authentication"):
        CardioGraphBuilder(unavailable).build_recordings(recordings, tmp_path)


def test_superset_uses_concept2_without_apple_watch_when_all_traces_available(recordings, tmp_path):
    for effort in recordings.efforts:
        effort.samples["hr"] = [120, 140, 160]
    result = CardioGraphBuilder(
        lambda _: pytest.fail("Apple Watch should not be read")
    ).build_recordings(recordings, tmp_path)
    timeline = result["graphs"][-1]
    assert timeline["heart_rate_sources"] == ["concept2"]
    assert timeline["active_heart_rate"] == {"mean_bpm": 140, "max_bpm": 160, "sample_count": 27}
    csv = pd.read_csv(tmp_path / timeline["file"].replace(".png", ".csv"))
    assert csv["source"].unique().tolist() == ["concept2"]
    assert len(csv) == 27


def test_superset_can_mix_concept2_and_apple_watch(recordings, tmp_path, monkeypatch):
    figures = []
    original = Figure.savefig

    def capture(figure, *args, **kwargs):
        figures.append(figure)
        return original(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    recordings.efforts[0].samples["hr"] = [120, 140, 160]
    result = CardioGraphBuilder(lambda _: health(recordings)).build_recordings(recordings, tmp_path)
    timeline = result["graphs"][-1]
    assert timeline["heart_rate_sources"] == ["apple_health", "concept2"]
    csv = pd.read_csv(tmp_path / timeline["file"].replace(".png", ".csv"))
    assert set(csv["source"]) == {"concept2", "apple_health"}
    labels = figures[-1].axes[1].get_legend_handles_labels()[1]
    assert labels == ["Heart rate (Concept2)", "Heart rate (Apple Watch)"]


def test_omitted_superset_member_suppresses_combined_upload(recordings, tmp_path):
    from fitness_tracker.sync_review.hevy_to_true_coach_result import (
        _graph_operations,
        _graph_replacements,
    )

    plan = recordings.plan
    plan["cardio_graphs"] = CardioGraphBuilder(lambda _: health(recordings)).build_recordings(
        recordings, tmp_path
    )
    decisions = {
        "items": [
            {
                "hevy_workout_item_id": i,
                "override_true_coach_workout_item_id": i + 100,
                "action": "omit" if i == 3 else "sync",
            }
            for i in (1, 2, 3)
        ]
    }
    request = {"update_workout_items": [{"body": {"workout_item": {"id": i}}} for i in (101, 102)]}
    operations = _graph_operations(plan, decisions, request)
    assert len(operations) == 2
    assert all(g["kind"] == "concept2_comparison" for g in operations)
    assert {g["true_coach_workout_item_id"] for g in operations} == {101, 102}
    assert len(_graph_replacements(plan, decisions, operations)) == 2
    plan["cardio_graphs"]["skipped"].append(
        {"hevy_workout_item_id": 1, "reason": "Missing evidence"}
    )
    assert [
        g["true_coach_workout_item_id"] for g in _graph_replacements(plan, decisions, operations)
    ] == [102]


def replacement_targets(recordings, directory, targets):
    """Review each Hevy item against its target without any heart-rate data."""
    from fitness_tracker.sync_review.hevy_to_true_coach_result import (
        _graph_operations,
        _graph_replacements,
    )

    plan = recordings.plan
    plan["cardio_graphs"] = CardioGraphBuilder(lambda _: None).build_recordings(
        recordings, directory
    )
    decisions = {
        "items": [
            {"hevy_workout_item_id": i, "override_true_coach_workout_item_id": t, "action": "sync"}
            for i, t in targets.items()
        ]
    }
    request = {
        "update_workout_items": [
            {"body": {"workout_item": {"id": t}}} for t in set(targets.values())
        ]
    }
    replacements = _graph_replacements(plan, decisions, _graph_operations(plan, decisions, request))
    return {r["true_coach_workout_item_id"]: len(r["files"]) for r in replacements}


def test_charts_without_heart_rate_still_replace_old_charts(recordings, tmp_path):
    targets = {1: 101, 2: 102, 3: 103}
    assert replacement_targets(recordings, tmp_path, targets) == {101: 2, 102: 1, 103: 1}
    assert recordings.plan["cardio_graphs"]["skipped"], "missing heart rate must stay reported"


def test_missing_superset_chart_keeps_old_charts(recordings, tmp_path):
    recordings.efforts[1].interval = recordings.efforts[0].interval
    assert replacement_targets(recordings, tmp_path, {1: 101, 2: 102, 3: 103}) == {}


def test_missing_chart_on_shared_target_keeps_old_charts(recordings, tmp_path):
    for item in recordings.plan["items"]:
        item["superset_id"] = None
    recordings.efforts = [e for e in recordings.efforts if e.item_id != 2]
    assert replacement_targets(recordings, tmp_path, {1: 101, 2: 101, 3: 103}) == {103: 1}
