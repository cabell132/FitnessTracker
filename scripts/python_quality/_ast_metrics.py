"""AST-based function metrics for Python quality audits."""

from __future__ import annotations

import ast
import math

from scripts.python_quality._models import _CoverageData, _FunctionMetric


class _FunctionAnalyzer:  # pylint: disable=too-few-public-methods
    """Analyze functions from one Python AST.

    Args:
        path (str): Project-relative Python file path.
        source_lines (list[str]): Source lines from the file.
        coverage (_CoverageData): Coverage.py evidence indexed by source path.
    """

    def __init__(
        self,
        path: str,
        source_lines: list[str],
        coverage: _CoverageData,
    ) -> None:
        self._class_stack: list[str] = []
        self._covered_lines = coverage.files.get(path, {}).get("executed", set())
        self._function_stack: list[str] = []
        self._missing_lines = coverage.files.get(path, {}).get("missing", set())
        self._path = path
        self._source_lines = source_lines
        self.functions: list[_FunctionMetric] = []

    def analyze(self, tree: ast.AST) -> list[_FunctionMetric]:
        """Return function metrics for every function in the AST.

        Args:
            tree (ast.AST): Parsed Python AST.

        Returns:
            list[_FunctionMetric]: Function metrics discovered in source order.
        """
        self._collect_from_node(tree)
        return self.functions

    def _collect_from_node(self, node: ast.AST) -> None:
        if isinstance(node, ast.ClassDef):
            self._class_stack.append(node.name)
            self._collect_from_body(node.body)
            self._class_stack.pop()
            return

        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            self._visit_function(node)
            return

        for child in ast.iter_child_nodes(node):
            self._collect_from_node(child)

    def _collect_from_body(self, body: list[ast.stmt]) -> None:
        for node in body:
            self._collect_from_node(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        qualified_name = ".".join([*self._class_stack, *self._function_stack, node.name])
        complexity = _ComplexityCounter()
        complexity.count_function(node)
        start_line = node.lineno
        end_line = getattr(node, "end_lineno", node.lineno)
        line_count = _count_non_empty_lines(self._source_lines, start_line, end_line)
        coverage = _function_coverage(
            range(start_line, end_line + 1),
            self._covered_lines,
            self._missing_lines,
        )
        crap = _crap_score(complexity.cyclomatic, coverage)

        self.functions.append(
            _FunctionMetric(
                cognitive=complexity.cognitive,
                coverage=coverage,
                crap=None if crap is None else round(crap, 2),
                cyclomatic=complexity.cyclomatic,
                end_line=end_line,
                lines=line_count,
                name=qualified_name,
                path=self._path,
                start_line=start_line,
            ),
        )

        self._function_stack.append(node.name)
        self._collect_from_body(node.body)
        self._function_stack.pop()


class _ComplexityCounter:  # pylint: disable=too-few-public-methods
    """Approximate cyclomatic and cognitive complexity for Python functions."""

    def __init__(self) -> None:
        self.cognitive = 0
        self.cyclomatic = 1

    def count_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Count complexity in a function without traversing nested definitions.

        Args:
            node (ast.FunctionDef | ast.AsyncFunctionDef): Function node to measure.
        """
        for child in node.body:
            self._count_node(child, nesting=0)

    def _count_node(self, node: ast.AST, nesting: int) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            return

        if isinstance(node, ast.If | ast.For | ast.AsyncFor | ast.While | ast.ExceptHandler):
            self._add_decision(nesting)
            self._count_children(node, nesting + 1)
            return

        if isinstance(node, ast.Match):
            cases = max(1, len(node.cases))
            self.cyclomatic += cases
            self.cognitive += cases + nesting
            self._count_children(node, nesting + 1)
            return

        if isinstance(node, ast.IfExp):
            self._add_decision(nesting)
            self._count_children(node, nesting)
            return

        if isinstance(node, ast.BoolOp):
            self._count_bool_op(node)
            self._count_children(node, nesting)
            return

        if isinstance(node, ast.comprehension):
            self.cyclomatic += 1 + len(node.ifs)
            self.cognitive += 1 + len(node.ifs)
            self._count_children(node, nesting)
            return

        self._count_children(node, nesting)

    def _count_bool_op(self, node: ast.BoolOp) -> None:
        increments = max(0, len(node.values) - 1)
        self.cyclomatic += increments
        self.cognitive += increments

    def _add_decision(self, nesting: int) -> None:
        self.cyclomatic += 1
        self.cognitive += 1 + nesting

    def _count_children(self, node: ast.AST, nesting: int) -> None:
        for child in ast.iter_child_nodes(node):
            self._count_node(child, nesting)


def _count_non_empty_lines(source_lines: list[str], start_line: int, end_line: int) -> int:
    selected = source_lines[start_line - 1 : end_line]
    return sum(1 for line in selected if line.strip())


def _function_coverage(
    lines: range,
    covered_lines: set[int],
    missing_lines: set[int],
) -> float | None:
    function_lines = set(lines)
    measured = function_lines.intersection(covered_lines.union(missing_lines))

    if not measured:
        return None

    return len(measured.intersection(covered_lines)) / len(measured)


def _crap_score(cyclomatic: int, coverage: float | None) -> float | None:
    if coverage is None:
        return None

    return cyclomatic**2 * math.pow(1 - coverage, 3) + cyclomatic
