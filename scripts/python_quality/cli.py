"""Command-line interface for the Python quality audit."""

from __future__ import annotations

import argparse
from pathlib import Path

from scripts.python_quality._audit import _build_report
from scripts.python_quality._models import _AuditOptions, _Thresholds
from scripts.python_quality._reports import (
    _print_report,
    _write_json_report,
    _write_markdown_report,
)


def main() -> int:
    """Run the Python quality audit.

    Returns:
        int: Process exit code.
    """
    args = _parse_args()
    root = Path(args.root).resolve()
    thresholds = _Thresholds(
        max_cognitive=args.max_cognitive,
        max_crap=args.max_crap,
        max_cyclomatic=args.max_cyclomatic,
        max_function_lines=args.max_function_lines,
    )
    options = _AuditOptions(
        base=args.base,
        coverage_path=Path(args.coverage),
        scope=args.scope,
        top=args.top,
    )
    report = _build_report(root, options, thresholds)

    if args.json_output:
        _write_json_report(Path(args.json_output), report)

    if args.markdown_output:
        _write_markdown_report(Path(args.markdown_output), report)

    _print_report(report)

    if args.fail_on_findings and report.findings:
        return 1

    if args.fail_on_degraded_evidence and report.degraded_evidence:
        return 1

    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit Python code health.")
    parser.add_argument("--root", default=".", help="Project root to audit")
    parser.add_argument("--base", default="origin/main", help="Git base ref for changed-file scope")
    parser.add_argument(
        "--scope",
        choices=("changed", "all"),
        default="changed",
        help="Audit only changed files when possible, or all source files",
    )
    parser.add_argument(
        "--coverage",
        default="reports/coverage.json",
        help="Coverage.py JSON file for CRAP scoring",
    )
    parser.add_argument("--json-output", default="reports/python-quality-audit.json")
    parser.add_argument("--markdown-output", default="reports/python-quality-audit.md")
    parser.add_argument("--max-cognitive", type=int, default=15)
    parser.add_argument("--max-crap", type=float, default=30.0)
    parser.add_argument("--max-cyclomatic", type=int, default=10)
    parser.add_argument("--max-function-lines", type=int, default=60)
    parser.add_argument("--top", type=int, default=20, help="Number of hotspots to show")
    parser.add_argument("--fail-on-findings", action="store_true")
    parser.add_argument("--fail-on-degraded-evidence", action="store_true")
    return parser.parse_args()
