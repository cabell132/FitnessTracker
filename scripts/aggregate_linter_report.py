"""Parse linter-analysis-output.txt into JSON + markdown summaries with per-directory rollups."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
ARROW_RE = re.compile(r"-->\s+(.+?):(\d+):(\d+)\s*$")
WOULD_REFORMAT_RE = re.compile(r"Would reformat:\s*(.+?)\s*$")
PYDOC_FILE_RE = re.compile(r"^(fitness_tracker[/\\].+\.py)\s*$")
PYDOC_VIOLATION_RE = re.compile(r"^\s*(\d+):\s+(DOC\d+):")
SLOPPY_ISSUE_RE = re.compile(r"^\s{2}(fitness_tracker[/\\][^:\s]+)\s*:\s*(\d+)\s+\S")


def strip_ansi(s: str) -> str:
    """Remove terminal color codes.

    Args:
        s (str): Text containing terminal escape sequences.

    Returns:
        str: Text without terminal escape sequences.
    """
    return ANSI_RE.sub("", s)


def norm_path(p: str) -> str:
    """Normalize diagnostic paths for grouping.

    Args:
        p (str): Path as printed by a linter.

    Returns:
        str: Trimmed path with forward slashes.
    """
    p = strip_ansi(p).strip()
    return p.replace("\\", "/")


def split_sections(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Split a combined report at its command headers.

    Args:
        lines (list[str]): Combined linter output lines.

    Returns:
        list[tuple[str, list[str]]]: Section titles paired with their diagnostic lines.
    """
    sections: list[tuple[str, list[str]]] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line.startswith("=" * 20) and i + 2 < n:
            title = lines[i + 1].strip()
            if i + 2 < n and lines[i + 2].startswith("=" * 20):
                i += 3
                buf: list[str] = []
                while i < n and not (
                    lines[i].startswith("=" * 20)
                    and i + 2 < n
                    and lines[i + 2].startswith("=" * 20)
                ):
                    if lines[i].startswith("--- exit code:"):
                        i += 1
                        break
                    buf.append(lines[i])
                    i += 1
                sections.append((title, buf))
                continue
        i += 1
    return sections


def parse_ruff_check(body: list[str]) -> dict[str, int]:
    """Count Ruff diagnostics by source path.

    Args:
        body (list[str]): Ruff check output lines.

    Returns:
        dict[str, int]: Diagnostic count for each source file.
    """
    counts: dict[str, int] = defaultdict(int)
    for raw in body:
        line = strip_ansi(raw)
        m = ARROW_RE.search(line)
        if m:
            counts[norm_path(m.group(1))] += 1
    return dict(counts)


def parse_ruff_format(body: list[str]) -> dict[str, int]:
    """Count files requiring Ruff formatting.

    Args:
        body (list[str]): Ruff format output lines.

    Returns:
        dict[str, int]: Formatting count for each source file.
    """
    counts: dict[str, int] = defaultdict(int)
    for raw in body:
        line = strip_ansi(raw)
        m = WOULD_REFORMAT_RE.match(line)
        if m:
            counts[norm_path(m.group(1))] += 1
    return dict(counts)


def parse_ty(body: list[str]) -> dict[str, int]:
    """Count each type diagnostic at its first source location.

    Args:
        body (list[str]): Type checker output lines.

    Returns:
        dict[str, int]: Diagnostic count for each primary source file.
    """
    counts: dict[str, int] = defaultdict(int)
    i = 0
    while i < len(body):
        if strip_ansi(body[i]).lstrip().startswith(("error[", "warning[")):
            j = i + 1
            primary: str | None = None
            while j < len(body):
                lj = strip_ansi(body[j])
                if j > i and (
                    lj.lstrip().startswith("error[") or lj.lstrip().startswith("warning[")
                ):
                    break
                m = ARROW_RE.search(lj)
                if m is not None and primary is None:
                    primary = norm_path(m.group(1))
                j += 1
            if primary is not None:
                counts[primary] += 1
            i = j
            continue
        i += 1
    return dict(counts)


def parse_pydoclint(body: list[str]) -> dict[str, int]:
    """Count docstring diagnostics associated with each source file.

    Args:
        body (list[str]): Docstring checker output lines.

    Returns:
        dict[str, int]: Diagnostic count for each source file.
    """
    counts: dict[str, int] = defaultdict(int)
    i = 0
    while i < len(body):
        if "System.Management.Automation.RemoteException" in body[i]:
            i += 1
            continue
        m = PYDOC_FILE_RE.match(body[i].strip())
        if m:
            j = i + 1
            while j < len(body) and not body[j].strip():
                j += 1
            if j < len(body) and PYDOC_VIOLATION_RE.match(body[j]):
                path = norm_path(m.group(1))
                while j < len(body) and PYDOC_VIOLATION_RE.match(body[j]):
                    counts[path] += 1
                    j += 1
                i = j
                continue
        i += 1
    return dict(counts)


def parse_pip_audit(body: list[str]) -> dict[str, int]:
    """Count vulnerable dependency rows.

    Args:
        body (list[str]): Dependency audit output lines.

    Returns:
        dict[str, int]: Issue counts keyed by dependency name.
    """
    counts: dict[str, int] = defaultdict(int)
    in_table = False
    for raw in body:
        line = strip_ansi(raw).rstrip()
        if line.startswith("Name ") and "Version" in line:
            in_table = True
            continue
        if not in_table:
            continue
        if line.startswith("Name ") and "Skip Reason" in line:
            break
        if not line.strip() or line.startswith("----"):
            continue
        parts = line.split()
        pkg = parts[0]
        if pkg == "Name":
            continue
        counts[f"(dependency) {pkg}"] += 1
    return dict(counts)


def parse_sloppylint(body: list[str]) -> dict[str, int]:
    """Count code-quality diagnostics by source path.

    Args:
        body (list[str]): Sloppylint output lines.

    Returns:
        dict[str, int]: Diagnostic count for each source file.
    """
    counts: dict[str, int] = defaultdict(int)
    for raw in body:
        line = strip_ansi(raw)
        m = SLOPPY_ISSUE_RE.match(line)
        if m:
            counts[norm_path(m.group(1))] += 1
    return dict(counts)


def parse_slop_detector(body: list[str]) -> dict[str, int]:
    """Count suspicious files in the detector table.

    Args:
        body (list[str]): Slop detector output lines.

    Returns:
        dict[str, int]: Flagged row counts keyed by displayed filename.
    """
    counts: dict[str, int] = defaultdict(int)
    flag_re = re.compile(
        r"^\s+(\S+\.py)\b.*\b(SUSPICIOUS|DEPENDENCY_NOISE)\b",
    )
    for raw in body:
        line = strip_ansi(raw)
        m = flag_re.match(line)
        if m:
            counts[f"(slop-detector) {m.group(1)}"] += 1
    return dict(counts)


def section_router(title: str) -> str | None:
    """Identify the linter that produced a report section.

    Args:
        title (str): Section heading from the combined report.

    Returns:
        str | None: Supported parser key, or None for unknown sections.
    """
    t = title.upper()
    routes = [
        ("ruff_check", "RUFF CHECK" in t),
        ("ruff_format", "RUFF FORMAT" in t),
        ("ty", t.strip().startswith("TY ") or "TY (" in t),
        ("pydoclint", "PYDOCLINT" in t),
        ("pip_audit", "PIP-AUDIT" in t),
        ("sloppylint", "SLOPPYLINT" in t),
        ("slop_detector", "SLOP DETECTOR" in t or "SLOP-DETECTOR" in t),
    ]
    return next((name for name, matched in routes if matched), None)


def build_tree(paths_counts: dict[str, int]) -> dict[str, Any]:
    """Group file counts into a directory tree with rolled-up totals.

    Args:
        paths_counts (dict[str, int]): Issue counts keyed by source path.

    Returns:
        dict[str, Any]: Root node with totals, direct files, and child directories.
    """

    def make_node(name: str) -> dict[str, Any]:
        return {"name": name, "total": 0, "direct_files": {}, "subdirs": {}}

    root = make_node(".")

    for rel, cnt in sorted(paths_counts.items(), key=lambda x: x[0]):
        parts = [p for p in norm_path(rel).split("/") if p]
        if not parts:
            root["total"] += cnt
            continue
        node = root
        node["total"] += cnt
        for i, part in enumerate(parts):
            is_last = i == len(parts) - 1
            if is_last:
                df = node["direct_files"]
                df[part] = df.get(part, 0) + cnt
            else:
                sd = node["subdirs"]
                if part not in sd:
                    sd[part] = make_node(part)
                node = sd[part]
                node["total"] += cnt
    return root


def rollup_list(node: dict[str, Any], path_prefix: str = "") -> list[dict[str, Any]]:
    """Flatten a report tree into depth-first directory and file rows.

    Args:
        node (dict[str, Any]): Directory tree node to flatten.
        path_prefix (str): Parent path for this node.

    Returns:
        list[dict[str, Any]]: Directory totals and individual file counts in display order.
    """
    rows: list[dict[str, Any]] = []
    name = node["name"]
    if name == ".":
        cur = path_prefix
    else:
        cur = f"{path_prefix}/{name}".strip("/") if path_prefix else name

    if name != ".":
        rows.append(
            {
                "path": cur,
                "issues": node["total"],
                "kind": "directory",
                "n_subdirs": len(node["subdirs"]),
                "n_files_here": len(node["direct_files"]),
            }
        )
    for sub in sorted(node["subdirs"].values(), key=lambda x: x["name"]):
        rows.extend(rollup_list(sub, cur))
    for fname, c in sorted(node["direct_files"].items()):
        fpath = f"{cur}/{fname}".strip("/")
        rows.append(
            {
                "path": fpath,
                "issues": c,
                "kind": "file",
                "n_subdirs": 0,
                "n_files_here": 0,
            }
        )
    return rows


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "-i",
        "--input",
        type=Path,
        default=Path("linter-analysis-output.txt"),
        help="Plain-text linter report",
    )
    ap.add_argument(
        "-o",
        "--json-out",
        type=Path,
        default=Path("linter-analysis-summary.json"),
    )
    ap.add_argument(
        "-m",
        "--md-out",
        type=Path,
        default=Path("linter-analysis-summary.md"),
    )
    return ap.parse_args()


def _parse_reports(lines: list[str]) -> dict[str, dict[str, int]]:
    parsers = {
        "ruff_check": parse_ruff_check,
        "ruff_format": parse_ruff_format,
        "ty": parse_ty,
        "pydoclint": parse_pydoclint,
        "pip_audit": parse_pip_audit,
        "sloppylint": parse_sloppylint,
        "slop_detector": parse_slop_detector,
    }

    by_linter: dict[str, dict[str, int]] = {}
    for title, body in split_sections(lines):
        key = section_router(title)
        if key and key in parsers:
            by_linter[key] = parsers[key](body)

    return by_linter


def _build_summary(by_linter: dict[str, dict[str, int]], source: Path) -> dict[str, Any]:
    summary_tools: dict[str, dict[str, Any]] = {}
    combined: dict[str, int] = defaultdict(int)
    for tool, fcounts in by_linter.items():
        total = sum(fcounts.values())
        summary_tools[tool] = {
            "issues": total,
            "files_touched": len(fcounts),
        }
        for fp, c in fcounts.items():
            combined[fp] += c

    grand = sum(summary_tools[t]["issues"] for t in summary_tools)

    trees_tool: dict[str, Any] = {tool: build_tree(fc) for tool, fc in by_linter.items()}
    tree_combined = build_tree(dict(combined))

    rollup_combined = rollup_list(tree_combined)
    rollup_by_linter = {t: rollup_list(trees_tool[t]) for t in trees_tool}

    out: dict[str, Any] = {
        "meta": {
            "source_report": str(source.as_posix()),
            "generated_utc": datetime.now(UTC).isoformat(),
        },
        "totals_by_linter": summary_tools,
        "grand_total_issues": grand,
        "per_linter_file_counts": by_linter,
        "trees_by_linter": trees_tool,
        "combined_tree": tree_combined,
        "rollups": {
            "combined": rollup_combined,
            "by_linter": rollup_by_linter,
        },
        "combined_flat_by_file": dict(sorted(combined.items(), key=lambda x: (-x[1], x[0]))),
    }

    return out


def _markdown_summary(report: dict[str, Any]) -> str:
    summary_tools = report["totals_by_linter"]
    by_linter = report["per_linter_file_counts"]
    grand = report["grand_total_issues"]
    md_lines = [
        "# Linter report summary",
        "",
        f"Generated from `{report['meta']['source_report']}`.",
        "",
        "## Totals by tool",
        "",
        "| Tool | Issues | Files affected |",
        "|------|-------:|---------------:|",
    ]
    for tool in sorted(summary_tools.keys()):
        s = summary_tools[tool]
        md_lines.append(f"| {tool} | {s['issues']} | {s['files_touched']} |")
    md_lines.append(
        f"| **combined (sum)** | **{grand}** | **{len(report['combined_flat_by_file'])}** |"
    )
    md_lines.extend(
        [
            "",
            "## Combined tree (directories + files, depth-first)",
            "",
            "| Path | Kind | Issues (rollup for dirs) | Subdirs | Files here |",
            "|------|------|--------------------------|---------|------------|",
        ]
    )
    md_lines.extend(
        f"| `{row['path']}` | {row['kind']} | {row['issues']} | "
        f"{row['n_subdirs']} | {row['n_files_here']} |"
        for row in report["rollups"]["combined"]
    )
    md_lines.extend(
        [
            "",
            "Per-tool rollups live in `rollups.by_linter` in the JSON file.",
            "",
            "## Per-tool top files (up to 15 each)",
            "",
        ]
    )
    for tool in sorted(by_linter.keys()):
        md_lines.append(f"### {tool}")
        md_lines.extend(["| File | Issues |", "|------|-------:|"])
        items = sorted(by_linter[tool].items(), key=lambda x: (-x[1], x[0]))[:15]
        for fp, c in items:
            md_lines.append(f"| `{fp}` | {c} |")
        md_lines.append("")

    return "\n".join(md_lines) + "\n"


def main() -> None:
    """Write JSON and Markdown summaries of the requested linter report."""
    args = _parse_args()
    text = args.input.read_text(encoding="utf-8", errors="replace")
    report = _build_summary(_parse_reports(text.splitlines()), args.input)
    args.json_out.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    args.md_out.write_text(_markdown_summary(report), encoding="utf-8")
    sys.stdout.write(f"Wrote {args.json_out} and {args.md_out}\n")


if __name__ == "__main__":
    main()
