"""Linter aggregation preserves diagnostic counts and directory totals."""

import pytest

from scripts.aggregate_linter_report import (
    build_tree,
    parse_pydoclint,
    parse_ty,
    rollup_list,
    section_router,
    split_sections,
)


def test_ty_counts_each_diagnostic_at_its_first_source_location():
    body = [
        "error[invalid-type]: first",
        " --> fitness_tracker/first.py:2:4",
        " --> fitness_tracker/second.py:7:1",
        "warning[unused]: second",
        " --> fitness_tracker/first.py:9:2",
        "error[configuration]: no source location",
    ]
    assert parse_ty(body) == {"fitness_tracker/first.py": 2}


def test_pydoclint_counts_only_consecutive_diagnostics_after_a_file():
    body = [
        "fitness_tracker/first.py",
        "",
        "  3: DOC101: Missing args",
        "  3: DOC103: Wrong args",
        "",
        "  4: DOC201: Not associated with a file",
        "fitness_tracker/second.py",
        "  7: DOC201: Missing return",
    ]
    assert parse_pydoclint(body) == {
        "fitness_tracker/first.py": 2,
        "fitness_tracker/second.py": 1,
    }


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("RUFF CHECK", "ruff_check"),
        ("Ruff format", "ruff_format"),
        ("ty (type checking)", "ty"),
        ("Pydoclint", "pydoclint"),
        ("pip-audit", "pip_audit"),
        ("Sloppylint", "sloppylint"),
        ("Slop detector", "slop_detector"),
        ("other output", None),
    ],
)
def test_routes_supported_report_sections(title, expected):
    assert section_router(title) == expected


def test_section_boundaries_and_directory_rollups():
    divider = "=" * 20
    lines = [
        divider,
        "RUFF CHECK",
        divider,
        "diagnostic",
        "--- exit code: 1",
        divider,
        "TY (types)",
        divider,
        "another diagnostic",
    ]
    assert split_sections(lines) == [
        ("RUFF CHECK", ["diagnostic"]),
        ("TY (types)", ["another diagnostic"]),
    ]
    tree = build_tree({"app/root.py": 2, "app/sub/child.py": 3})
    assert tree["total"] == 5
    assert [(row["path"], row["issues"]) for row in rollup_list(tree)] == [
        ("app", 5),
        ("app/sub", 3),
        ("app/sub/child.py", 3),
        ("app/root.py", 2),
    ]
