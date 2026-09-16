"""Project discovery and evidence loading for Python quality audits."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import Any

from scripts.python_quality._models import (
    DEFAULT_EXCLUDES,
    _AuditEvidence,
    _AuditOptions,
    _CoverageData,
    _SourceInventory,
)


def _source_inventory(root: Path) -> _SourceInventory:
    pyproject = _load_pyproject(root)
    source_roots = _source_roots(root, pyproject)
    source_files = _python_files(source_roots, root)
    module_index = _module_index(source_files, root, source_roots)
    return _SourceInventory(files=source_files, module_index=module_index)


def _audit_evidence(
    root: Path,
    source_files: list[Path],
    options: _AuditOptions,
) -> _AuditEvidence:
    coverage = _load_coverage(root / options.coverage_path, root)
    churn = _git_churn(root)
    audited_files, base_warning = _audited_files(
        root,
        source_files,
        options,
    )
    return _AuditEvidence(
        audited_files=audited_files,
        base_warning=base_warning,
        churn=churn,
        coverage=coverage,
    )


def _load_pyproject(root: Path) -> dict[str, Any]:
    path = root / "pyproject.toml"

    if not path.exists():
        return {}

    with path.open("rb") as file:
        return tomllib.load(file)


def _source_roots(root: Path, pyproject: dict[str, Any]) -> list[Path]:
    ty_include = pyproject.get("tool", {}).get("ty", {}).get("src", {}).get("include", [])
    roots = [root / path for path in ty_include if isinstance(path, str)]

    if (root / "src").is_dir():
        roots.append(root / "src")

    roots.extend(path for path in root.iterdir() if _is_package_root(path))

    unique_roots = []
    seen = set()

    for path in roots:
        resolved = path.resolve()

        if resolved in seen or not resolved.exists():
            continue

        seen.add(resolved)
        unique_roots.append(resolved)

    return unique_roots or [root]


def _is_package_root(path: Path) -> bool:
    return path.is_dir() and not _is_excluded(path) and (path / "__init__.py").exists()


def _python_files(source_roots: list[Path], project_root: Path) -> list[Path]:
    files: list[Path] = []

    for source_root in source_roots:
        for path in source_root.rglob("*.py"):
            if _is_excluded(path) or path.name.endswith(".pyi"):
                continue

            try:
                path.relative_to(project_root)
            except ValueError:
                continue

            files.append(path)

    return sorted(set(files))


def _is_excluded(path: Path) -> bool:
    return any(part in DEFAULT_EXCLUDES for part in path.parts)


def _module_index(
    files: list[Path],
    project_root: Path,
    source_roots: list[Path],
) -> dict[str, str]:
    index: dict[str, str] = {}

    for file in files:
        module = _module_name(file, project_root, source_roots)

        if module:
            index[module] = _relative_path(file, project_root)

    return index


def _module_name(file: Path, project_root: Path, source_roots: list[Path]) -> str | None:
    base = _module_base(file, project_root, source_roots)

    try:
        relative = file.relative_to(base)
    except ValueError:
        return None

    parts = list(relative.with_suffix("").parts)

    if parts[-1:] == ["__init__"]:
        parts = parts[:-1]

    return ".".join(parts)


def _module_base(file: Path, project_root: Path, source_roots: list[Path]) -> Path:
    matching_roots = [root for root in source_roots if _is_relative_to(file, root)]
    source_root = max(matching_roots, key=lambda path: len(path.parts), default=project_root)

    if source_root.name == "src":
        return source_root

    if (source_root / "__init__.py").exists():
        return source_root.parent

    return source_root


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _load_coverage(path: Path, project_root: Path) -> _CoverageData:
    if not path.exists():
        return _CoverageData(files={}, path=None)

    data = json.loads(path.read_text())
    files: dict[str, dict[str, set[int]]] = {}

    for file_path, file_data in data.get("files", {}).items():
        normalized = _normalize_coverage_path(Path(file_path), project_root)
        files[normalized] = {
            "executed": set(file_data.get("executed_lines", [])),
            "missing": set(file_data.get("missing_lines", [])),
        }

    return _CoverageData(files=files, path=_relative_path(path, project_root))


def _normalize_coverage_path(path: Path, project_root: Path) -> str:
    absolute = path if path.is_absolute() else project_root / path

    try:
        return _relative_path(absolute.resolve(), project_root)
    except ValueError:
        return path.as_posix()


def _git_churn(root: Path) -> dict[str, int] | None:
    result = _run_git(root, ["log", "--since=6 months", "--name-only", "--format="])

    if result.returncode != 0:
        return None

    churn: dict[str, int] = defaultdict(int)

    for line in result.stdout.splitlines():
        path = line.strip()

        if path.endswith(".py"):
            churn[path] += 1

    return dict(churn)


def _audited_files(
    root: Path,
    source_files: list[Path],
    options: _AuditOptions,
) -> tuple[set[str], str | None]:
    all_files = {_relative_path(path, root) for path in source_files}

    if options.scope == "all":
        return all_files, None

    result = _run_git(root, ["diff", "--name-only", f"{options.base}...HEAD", "--", "*.py"])

    if result.returncode != 0:
        return all_files, f"Git base '{options.base}' is unavailable; audited all source files."

    changed = {line.strip() for line in result.stdout.splitlines() if line.strip().endswith(".py")}
    audited = all_files.intersection(changed)
    return audited, None


def _run_git(root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git")

    if git is None:
        return subprocess.CompletedProcess(
            args=["git", *args],
            returncode=127,
            stdout="",
            stderr="git executable not found",
        )

    return subprocess.run(  # noqa: S603
        [git, *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def _local_imports(tree: ast.AST, relative_path: str, module_index: dict[str, str]) -> set[str]:
    imports: set[str] = set()
    current_module = _module_for_relative_path(relative_path, module_index)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.update(_resolve_import(alias.name, module_index))
        elif isinstance(node, ast.ImportFrom):
            imports.update(_resolve_from_import(node, current_module, module_index))

    return {path for path in imports if path}


def _module_for_relative_path(relative_path: str, module_index: dict[str, str]) -> str | None:
    for module, path in module_index.items():
        if path == relative_path:
            return module

    return None


def _resolve_import(module: str, module_index: dict[str, str]) -> set[str]:
    parts = module.split(".")
    resolved = set()

    for index in range(len(parts), 0, -1):
        candidate = ".".join(parts[:index])

        if candidate in module_index:
            resolved.add(module_index[candidate])
            break

    return resolved


def _resolve_from_import(
    node: ast.ImportFrom,
    current_module: str | None,
    module_index: dict[str, str],
) -> set[str]:
    base_module = _absolute_from_module(node, current_module)
    resolved = set()

    if base_module:
        resolved.update(_resolve_import(base_module, module_index))

    for alias in node.names:
        if alias.name == "*":
            continue

        candidate = ".".join(part for part in (base_module, alias.name) if part)
        resolved.update(_resolve_import(candidate, module_index))

    return resolved


def _absolute_from_module(node: ast.ImportFrom, current_module: str | None) -> str | None:
    if node.level == 0:
        return node.module

    if current_module is None:
        return node.module

    parts = current_module.split(".")
    package_parts = parts[:-1]
    base_parts = package_parts[: max(0, len(package_parts) - node.level + 1)]

    if node.module:
        base_parts.extend(node.module.split("."))

    return ".".join(base_parts) if base_parts else None


def _relative_path(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()
