"""Report rendering for Python quality audits."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

from scripts.python_quality._models import _AuditReport, _FileMetric, _Finding


def _write_json_report(path: Path, report: _AuditReport) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(report), indent=2) + "\n")


def _write_markdown_report(path: Path, report: _AuditReport) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_markdown_report(report))


def _markdown_report(report: _AuditReport) -> str:
    lines = [
        "# Python Quality Audit",
        "",
        f"- Source files: {report.source_files}",
        f"- Functions: {report.function_count}",
        f"- Audited files: {len(report.audited_files)}",
        f"- Coverage matched functions: {report.coverage_matched_functions}",
        f"- Findings: {len(report.findings)}",
        "",
    ]

    if report.degraded_evidence:
        lines.extend(["## Degraded Evidence", ""])
        lines.extend(f"- {item}" for item in report.degraded_evidence)
        lines.append("")

    lines.extend(["## Findings", ""])
    lines.extend(_finding_lines(report.findings) or ["No findings."])
    lines.extend(["", "## Hotspots", ""])
    lines.extend(_hotspot_lines(report.hotspot_files) or ["No hotspots."])
    lines.append("")
    return "\n".join(lines)


def _print_report(report: _AuditReport) -> None:
    lines = [
        "Python quality audit",
        f"  source files: {report.source_files}",
        f"  functions: {report.function_count}",
        f"  audited files: {len(report.audited_files)}",
        f"  coverage matched functions: {report.coverage_matched_functions}",
        f"  findings: {len(report.findings)}",
    ]
    if report.degraded_evidence:
        lines.append("\nDegraded evidence:")
        lines.extend(f"  - {item}" for item in report.degraded_evidence)
    lines.append("\nFindings:")
    lines.extend(_finding_lines(report.findings) or ["  none"])
    lines.append("\nHotspots:")
    lines.extend(_hotspot_lines(report.hotspot_files[:10]) or ["  none"])
    sys.stdout.write("\n".join(lines) + "\n")


def _finding_lines(findings: list[_Finding]) -> list[str]:
    return [
        f"- {finding.path}:{finding.line} `{finding.name}` "
        f"cyclomatic={finding.cyclomatic} cognitive={finding.cognitive} "
        f"crap={_format_optional_score(finding.crap)} ({', '.join(finding.reasons)})"
        for finding in findings
    ]


def _hotspot_lines(hotspots: list[_FileMetric]) -> list[str]:
    return [
        f"- {metric.path}: risk={metric.risk} churn={metric.churn} "
        f"fan-in={metric.fan_in} fan-out={metric.fan_out} "
        f"max-crap={_format_optional_score(metric.max_crap)} "
        f"max-cyclomatic={metric.max_cyclomatic}"
        for metric in hotspots
    ]


def _format_optional_score(score: float | None) -> str:
    return "n/a" if score is None else str(score)
