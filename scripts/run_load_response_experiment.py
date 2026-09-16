"""Execute the local load-response research notebook without a Jupyter server.

Run from the repository root with:
    uv run python scripts/run_load_response_experiment.py
"""

import contextlib
import io
from pathlib import Path
from typing import Any

import nbformat


def execute_cell(cell: Any, namespace: dict[str, Any], count: int) -> None:
    """Execute one reviewed local notebook cell and retain its stdout.

    Args:
        cell (Any): Local code cell to run.
        namespace (dict[str, Any]): Shared notebook globals.
        count (int): Execution count to record.
    """
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exec(compile(cell.source, "load-response-experiment.ipynb", "exec"), namespace)  # noqa: S102
    cell.execution_count = count
    cell.outputs = []
    if output.getvalue():
        cell.outputs.append(nbformat.v4.new_output("stream", name="stdout", text=output.getvalue()))
        print(output.getvalue(), end="")  # noqa: T201


def main() -> None:
    """Run the research cells, validate notebook structure, and save outputs."""
    path = Path("docs/research/load-response-experiment.ipynb")
    notebook = nbformat.read(path, as_version=4)
    namespace: dict[str, Any] = {}
    code_cells = (cell for cell in notebook.cells if cell.cell_type == "code")
    for count, cell in enumerate(code_cells, start=1):
        execute_cell(cell, namespace, count)
    nbformat.validate(notebook)
    nbformat.write(notebook, path)


if __name__ == "__main__":
    main()
