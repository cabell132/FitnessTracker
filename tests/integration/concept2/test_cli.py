"""Targeted CLI works without unrelated service credentials."""

import json
from pathlib import Path

from fitness_tracker.cli import main


def test_saved_preview_can_be_imported_repeatedly_in_a_disposable_database(
    tmp_path, payload, capsys
):
    preview = tmp_path / "preview.json"
    preview.write_text(json.dumps([{"raw_result": payload, "raw_strokes": None}]))
    database = tmp_path / "sandbox.db"
    assert main(["concept2", "init-sandbox", "--database-path", str(database)]) == 0
    args = ["concept2", "import", "--database-path", str(database), "--input", str(preview)]
    capsys.readouterr()
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["imported"] == 1
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["unchanged"] == 1


def test_sandbox_creation_refuses_to_overwrite_existing_file(tmp_path, capsys):
    database = tmp_path / "existing.db"
    database.write_text("preserve")
    assert main(["concept2", "init-sandbox", "--database-path", str(database)]) == 1
    assert database.read_text() == "preserve"


def test_preview_does_not_connect_to_database(monkeypatch, capsys):
    monkeypatch.delenv("CONCEPT2_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("DATABASE_URL", "invalid://should-not-be-used")
    assert main(["concept2", "preview"]) == 1
    assert "CONCEPT2_ACCESS_TOKEN" in capsys.readouterr().err
