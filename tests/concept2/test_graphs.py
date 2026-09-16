"""Pace attachments preserve native units and reject ambiguous source evidence."""

from pathlib import Path

from matplotlib.figure import Figure
from PIL import Image
import pytest

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.cli import main
from fitness_tracker.sync.concept2_tracker.graphs import generate_pace_graph


def document(payload, **changes):
    return ResultDocument.parse(
        dict(payload, **changes),
        {"data": [{"t": 10, "p": 0}, {"t": 20, "p": 1250}, {"t": 40, "p": 1200}]},
    )


def test_png_compares_efforts_on_shared_scales_with_correct_units(tmp_path, payload, monkeypatch):
    figures = []
    save = Figure.savefig

    def capture(figure, *args, **kwargs):
        figures.append(
            {
                "axes": [(axis.get_xlim(), axis.get_ylim()) for axis in figure.axes],
                "raw": [list(axis.lines[0].get_ydata()) for axis in figure.axes],
                "headings": [text.get_text() for text in figure.texts],
            }
        )
        return save(figure, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture)
    output = tmp_path / "session.png"
    generate_pace_graph(
        [document(payload), document(payload, id=124, distance=200, time=495)], output
    )
    with Image.open(output) as png:
        assert png.format == "PNG"
        assert png.width >= 1600
    assert figures[0]["axes"][0] == figures[0]["axes"][1]
    assert figures[0]["raw"][0][1:] == [125, 120]
    assert any(
        "600 m total" in text and "2:27.2 working time" in text for text in figures[0]["headings"]
    )
    assert not any("Three efforts" in text for text in figures[0]["headings"])


@pytest.mark.parametrize(
    "changes",
    [{"type": "bike"}, {"workout_type": "VariableInterval"}, {"time": 1}, {"distance": 0}],
)
def test_unsupported_effort_does_not_write_a_graph(tmp_path, payload, changes):
    output = tmp_path / "invalid.png"
    with pytest.raises(ValueError, match=r"effort|Pace graphs|Stroke times"):
        generate_pace_graph([document(payload, **changes)], output)
    assert not output.exists()


def test_missing_strokes_and_duplicate_efforts_are_rejected(tmp_path, payload):
    for documents in ([], [ResultDocument.parse(payload)], [document(payload), document(payload)]):
        with pytest.raises(ValueError, match=r"Supply|recorded strokes"):
            generate_pace_graph(documents, tmp_path / "invalid.png")


def test_existing_output_is_preserved(tmp_path, payload):
    output = tmp_path / "existing.png"
    output.write_bytes(b"keep existing attachment")
    with pytest.raises(FileExistsError):
        generate_pace_graph([document(payload)], output)
    assert output.read_bytes() == b"keep existing attachment"


def test_cli_generates_from_saved_preview_without_credentials(tmp_path, payload):
    import json

    sample = document(payload)
    saved = tmp_path / "preview.json"
    saved.write_text(
        json.dumps([{"raw_result": sample.raw_result, "raw_strokes": sample.raw_strokes}])
    )
    output = tmp_path / "single.png"
    assert main(["concept2", "graph", "--input", str(saved), "--output", str(output)]) == 0
    assert output.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
