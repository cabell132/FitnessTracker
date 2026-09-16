"""Data structures shared by the Python quality audit implementation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


DEFAULT_EXCLUDES = (
    ".git",
    ".hg",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "htmlcov",
    "node_modules",
    "reports",
    "site-packages",
    "tests",
    "venv",
    "vendor",
)


@dataclass(frozen=True)
class _Thresholds:
    """Health thresholds for findings and exit status."""

    max_cognitive: int
    max_crap: float
    max_cyclomatic: int
    max_function_lines: int


@dataclass(frozen=True)
class _AuditOptions:
    """Runtime audit options resolved from the command-line interface."""

    base: str
    coverage_path: Path
    scope: str
    top: int


@dataclass(frozen=True)
class _CoverageData:
    """Coverage.py JSON data normalized by relative file path."""

    files: dict[str, dict[str, set[int]]]
    path: str | None


@dataclass
class _FunctionMetric:  # pylint: disable=too-many-instance-attributes
    """Per-function health metric."""

    cognitive: int
    coverage: float | None
    crap: float | None
    cyclomatic: int
    end_line: int
    lines: int
    name: str
    path: str
    start_line: int


@dataclass
class _FileMetric:  # pylint: disable=too-many-instance-attributes
    """Per-file graph and health metric."""

    churn: int | None
    fan_in: int
    fan_out: int
    functions: int
    imports: list[str]
    lines: int
    max_cognitive: int
    max_crap: float | None
    max_cyclomatic: int
    path: str
    risk: float


@dataclass(frozen=True)
class _Finding:
    """Threshold violation found by the audit."""

    cognitive: int
    crap: float | None
    cyclomatic: int
    line: int
    name: str
    path: str
    reasons: list[str]


@dataclass(frozen=True)
class _AuditReport:  # pylint: disable=too-many-instance-attributes
    """Serializable audit report."""

    audited_files: list[str]
    base: str | None
    coverage_file: str | None
    coverage_matched_functions: int
    degraded_evidence: list[str]
    file_metrics: list[_FileMetric]
    findings: list[_Finding]
    function_count: int
    hotspot_files: list[_FileMetric]
    source_files: int


@dataclass(frozen=True)
class _SourceInventory:
    """Discovered source files and local module names."""

    files: list[Path]
    module_index: dict[str, str]


@dataclass(frozen=True)
class _AuditEvidence:
    """External evidence used to rank and scope the audit."""

    audited_files: set[str]
    base_warning: str | None
    churn: dict[str, int] | None
    coverage: _CoverageData
