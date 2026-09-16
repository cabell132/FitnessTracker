"""Reporting commands keep JSON, Markdown and terminal results consistent."""

import json

import pytest

from scripts import aggregate_linter_report
from scripts.python_quality import cli


def test_linter_aggregation_writes_counts_and_rollups(tmp_path, monkeypatch, capsys):
    source = tmp_path / "linters.txt"
    source.write_text("=" * 20 + "\nRUFF CHECK\n" + "=" * 20 + "\n --> app/code.py:2:1\n")
    report = tmp_path / "report.json"
    markdown = tmp_path / "report.md"
    monkeypatch.setattr(
        "sys.argv", ["aggregate", "-i", str(source), "-o", str(report), "-m", str(markdown)]
    )
    aggregate_linter_report.main()
    data = json.loads(report.read_text())
    assert data["grand_total_issues"] == 1
    assert data["totals_by_linter"] == {"ruff_check": {"issues": 1, "files_touched": 1}}
    assert data["combined_flat_by_file"] == {"app/code.py": 1}
    assert data["rollups"]["combined"][0]["path"] == "app"
    assert "| ruff_check | 1 | 1 |" in markdown.read_text()
    assert "Wrote " in capsys.readouterr().out


@pytest.fixture
def sample_project(tmp_path):
    package = tmp_path / "sample"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "helper.py").write_text("def value():\n    return 1\n")
    (package / "main.py").write_text(
        "from sample.helper import value\n\ndef choose(flag):\n    if flag:\n        return value()\n    return 0\n"
    )
    coverage = tmp_path / "coverage.json"
    coverage.write_text(
        json.dumps(
            {"files": {"sample/main.py": {"executed_lines": [3, 4, 5], "missing_lines": [6]}}}
        )
    )
    return tmp_path


def test_quality_audit_reports_imports_coverage_and_thresholds(sample_project, monkeypatch, capsys):
    tmp_path = sample_project
    coverage = tmp_path / "coverage.json"
    report = tmp_path / "audit.json"
    markdown = tmp_path / "audit.md"
    monkeypatch.setattr(
        "sys.argv",
        [
            "quality",
            "--root",
            str(tmp_path),
            "--scope",
            "all",
            "--coverage",
            str(coverage),
            "--json-output",
            str(report),
            "--markdown-output",
            str(markdown),
            "--max-cyclomatic",
            "1",
            "--fail-on-findings",
        ],
    )
    assert cli.main() == 1
    data = json.loads(report.read_text())
    assert data["source_files"] == 3
    assert data["function_count"] == 2
    assert data["coverage_matched_functions"] == 1
    assert data["findings"][0]["name"] == "choose"
    assert data["findings"][0]["cyclomatic"] == 2
    assert data["findings"][0]["crap"] == 2.06
    metrics = {row["path"]: row for row in data["file_metrics"]}
    assert metrics["sample/main.py"]["fan_out"] == 1
    assert metrics["sample/helper.py"]["fan_in"] == 1
    assert "Git churn is unavailable" in data["degraded_evidence"][0]
    assert "`choose` cyclomatic=2" in markdown.read_text()
    assert "coverage matched functions: 1" in capsys.readouterr().out
