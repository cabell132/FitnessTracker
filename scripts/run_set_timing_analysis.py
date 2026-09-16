"""Run the read-only timing research notebook from the repository root.

Command: uv run python scripts/run_set_timing_analysis.py
"""

import contextlib
import io
from pathlib import Path
from typing import Any

import nbformat


def execute_cell(cell: Any, namespace: dict[str, Any], count: int) -> None:
    """Execute one local research cell and save its printed evidence.

    Args:
        cell (Any): Reviewed local notebook code cell.
        namespace (dict[str, Any]): Shared execution namespace.
        count (int): Sequential execution number.
    """
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exec(compile(cell.source, "set-timing-analysis.ipynb", "exec"), namespace)  # noqa: S102
    cell.execution_count = count
    cell.outputs = []
    if output.getvalue():
        cell.outputs.append(nbformat.v4.new_output("stream", name="stdout", text=output.getvalue()))
        print(output.getvalue(), end="")  # noqa: T201


def main() -> None:
    """Execute all timing cells and validate the saved notebook."""
    path = Path("docs/research/set-timing-analysis.ipynb")
    notebook = nbformat.read(path, as_version=4)
    namespace: dict[str, Any] = {}
    cells = (cell for cell in notebook.cells if cell.cell_type == "code")
    for count, cell in enumerate(cells, start=1):
        execute_cell(cell, namespace, count)
    nbformat.validate(notebook)
    nbformat.write(notebook, path)


if __name__ == "__main__":
    main()
