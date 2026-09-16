"""Build Python quality audit reports from project evidence."""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from scripts.python_quality._ast_metrics import _FunctionAnalyzer, _count_non_empty_lines
from scripts.python_quality._models import (
    _AuditOptions,
    _AuditReport,
    _AuditEvidence,
    _FileMetric,
    _Finding,
    _FunctionMetric,
    _Thresholds,
)
from scripts.python_quality._project import (
    _audit_evidence,
    _local_imports,
    _relative_path,
    _source_inventory,
)


def _build_report(
    root: Path,
    options: _AuditOptions,
    thresholds: _Thresholds,
) -> _AuditReport:
    return _AuditBuilder(root, options, thresholds).build_report()


class _AuditBuilder:  # pylint: disable=too-few-public-methods
    """Build a quality report from project source and evidence.

    Args:
        root (Path): Project root to audit.
        options (_AuditOptions): Runtime audit options.
        thresholds (_Thresholds): Thresholds used to create findings.
    """

    def __init__(self, root: Path, options: _AuditOptions, thresholds: _Thresholds) -> None:
        self._root = root
        self._options = options
        self._thresholds = thresholds

    def build_report(self) -> _AuditReport:
        """Return the complete audit report.

        Returns:
            _AuditReport: Source-health report for the configured project.
        """
        inventory = _source_inventory(self._root)
        evidence = _audit_evidence(self._root, inventory.files, self._options)
        metrics, functions = _FileAnalyzer(self._root, inventory.module_index, evidence).analyze(
            inventory.files
        )
        _apply_fan_in(metrics)

        findings = _findings(functions, evidence.audited_files, self._thresholds)
        degraded = _degraded_evidence(evidence.base_warning, evidence.coverage.path, evidence.churn)
        hotspots = sorted(metrics, key=lambda metric: metric.risk, reverse=True)[
            : self._options.top
        ]

        return _AuditReport(
            audited_files=sorted(evidence.audited_files),
            base=self._options.base if self._options.scope == "changed" else None,
            coverage_file=evidence.coverage.path,
            coverage_matched_functions=sum(
                1 for function in functions if function.coverage is not None
            ),
            degraded_evidence=degraded,
            file_metrics=sorted(metrics, key=lambda metric: metric.path),
            findings=findings,
            function_count=len(functions),
            hotspot_files=hotspots,
            source_files=len(inventory.files),
        )


class _FileAnalyzer:
    """Analyze source files against one project's import and coverage evidence.

    Args:
        root (Path): Project root used to resolve source paths.
        module_index (dict[str, str]): Local module names and their source paths.
        evidence (_AuditEvidence): Coverage and churn evidence for the project.
    """

    def __init__(self, root: Path, module_index: dict[str, str], evidence: _AuditEvidence) -> None:
        self._root = root
        self._module_index = module_index
        self._evidence = evidence

    def analyze(self, files: list[Path]) -> tuple[list[_FileMetric], list[_FunctionMetric]]:
        """Collect file and function metrics for the project inventory.

        Args:
            files (list[Path]): Source files to analyze.

        Returns:
            tuple[list[_FileMetric], list[_FunctionMetric]]: File and function metrics.
        """
        metrics: list[_FileMetric] = []
        functions: list[_FunctionMetric] = []
        for path in files:
            metric, file_functions = self._analyze_file(path)
            metrics.append(metric)
            functions.extend(file_functions)
        return metrics, functions

    def _analyze_file(self, path: Path) -> tuple[_FileMetric, list[_FunctionMetric]]:
        relative_path = _relative_path(path, self._root)
        source = path.read_text()
        source_lines = source.splitlines()
        tree = ast.parse(source, filename=relative_path)
        functions = _FunctionAnalyzer(relative_path, source_lines, self._evidence.coverage).analyze(
            tree
        )
        imports = _local_imports(tree, relative_path, self._module_index)
        max_crap = _max_optional(function.crap for function in functions)
        churn = self._evidence.churn
        metric = _FileMetric(
            churn=None if churn is None else churn.get(relative_path, 0),
            fan_in=0,
            fan_out=len(imports),
            functions=len(functions),
            imports=sorted(imports),
            lines=_count_non_empty_lines(source_lines, 1, len(source_lines)),
            max_cognitive=max((function.cognitive for function in functions), default=0),
            max_crap=None if max_crap is None else round(max_crap, 2),
            max_cyclomatic=max((function.cyclomatic for function in functions), default=0),
            path=relative_path,
            risk=0.0,
        )
        metric.risk = round(_file_risk(metric), 2)
        return metric, functions


def _apply_fan_in(metrics: list[_FileMetric]) -> None:
    fan_in: dict[str, int] = defaultdict(int)

    for metric in metrics:
        for imported in metric.imports:
            fan_in[imported] += 1

    for metric in metrics:
        metric.fan_in = fan_in.get(metric.path, 0)
        metric.risk = round(metric.risk + metric.fan_in, 2)


def _findings(
    functions: list[_FunctionMetric],
    audited_files: set[str],
    thresholds: _Thresholds,
) -> list[_Finding]:
    findings = []

    for function in functions:
        if function.path not in audited_files:
            continue

        reasons = _finding_reasons(function, thresholds)

        if reasons:
            findings.append(
                _Finding(
                    cognitive=function.cognitive,
                    crap=function.crap,
                    cyclomatic=function.cyclomatic,
                    line=function.start_line,
                    name=function.name,
                    path=function.path,
                    reasons=reasons,
                ),
            )

    return sorted(findings, key=lambda finding: (finding.path, finding.line))


def _finding_reasons(function: _FunctionMetric, thresholds: _Thresholds) -> list[str]:
    reasons = []

    if function.cyclomatic > thresholds.max_cyclomatic:
        reasons.append(f"cyclomatic {function.cyclomatic}>{thresholds.max_cyclomatic}")

    if function.cognitive > thresholds.max_cognitive:
        reasons.append(f"cognitive {function.cognitive}>{thresholds.max_cognitive}")

    if function.crap is not None and function.crap > thresholds.max_crap:
        reasons.append(f"crap {function.crap}>{thresholds.max_crap}")

    if function.lines > thresholds.max_function_lines:
        reasons.append(f"lines {function.lines}>{thresholds.max_function_lines}")

    return reasons


def _degraded_evidence(
    base_warning: str | None,
    coverage_path: str | None,
    churn: dict[str, int] | None,
) -> list[str]:
    degraded = []

    if base_warning:
        degraded.append(base_warning)

    if coverage_path is None:
        degraded.append(
            "Coverage JSON is unavailable; CRAP scores and coverage-driven risk are unavailable."
        )

    if churn is None:
        degraded.append("Git churn is unavailable; hotspot ranking excludes change frequency.")

    return degraded


def _max_optional(values: Iterable[float | None]) -> float | None:
    present_values = [value for value in values if value is not None]
    return max(present_values, default=None)


def _file_risk(metric: _FileMetric) -> float:
    crap_score = 0.0 if metric.max_crap is None else metric.max_crap
    churn_score = 0 if metric.churn is None else min(metric.churn, 20) * 1.5
    return crap_score + metric.max_cyclomatic + metric.fan_out + churn_score
