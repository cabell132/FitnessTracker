"""Render pilot agreement, cohort limitations, cost and observed errors."""

import statistics
from collections import defaultdict
from pathlib import Path

from pydantic import JsonValue

from scripts.jev_evaluation.models import MODEL, Case


def report(directory: Path, records: list[dict[str, JsonValue]], cases: list[Case]) -> None:
    """Render small-sample performance with errors and cohorts kept separate.

    Args:
        directory (Path): Local evaluation artifact directory.
        records (list[dict[str, JsonValue]]): Persisted responses, scores and request timings.
        cases (list[Case]): Selected frozen reference cases.
    """
    rows = [row for record in records for row in record["scores"]]
    groups = defaultdict(list)
    for row in rows:
        groups[(row["cohort"], row["task"])].append(row)
    lines = [
        "# Jev Routine judgment pilot",
        "",
        f"Model: `{MODEL}`. Cases: {len(records)}/{len(cases)}. Decisions: {len(rows)}.",
        "",
        "Reference labels were reviewed by agents before inference; "
        "see each case's label basis for its evidence.",
        "Cases are purposively selected, correlated within Workouts and not a production holdout.",
    ]
    lines.extend(_task_limitations(cases))
    lines.extend(
        [
            "",
            "| Cohort | Task | Reference matches / decisions | Agreement |",
            "| --- | --- | ---: | ---: |",
        ]
    )
    for (cohort, task), values in sorted(groups.items()):
        correct = sum(row["correct"] for row in values)
        lines.append(
            f"| {cohort} | {task} | {correct}/{len(values)} | {correct / len(values):.1%} |"
        )
    lines.extend(_request_costs(records))
    lines.extend(_decision_details(rows))
    (directory / "report.md").write_text("\n".join(lines) + "\n")


def _task_limitations(cases: list[Case]) -> list[str]:
    """State the evidence limitations specific to the selected tasks.

    Args:
        cases (list[Case]): Selected frozen reference cases.

    Returns:
        list[str]: Task-specific evidence caveats as Markdown lines.
    """
    lines = []
    tasks = {case.task for case in cases}
    if "timer_purpose" in tasks:
        lines.extend(
            [
                "Timer scores measure agreement with previous agent choices, "
                "not verified timer correctness.",
                "The Athlete reports timers are often wrong and are not always corrected.",
            ]
        )
    if "template_choice" in tasks:
        lines.append(
            "Template shortlists are reconstructed tests, not historical catalogue replay."
        )
    if "set_role" in tasks:
        lines.append(
            "Real set-role references use explicit performed warmup/normal tags; "
            "these are evidence of Athlete intent, not independent proof of Coach intent."
        )
    return lines


def _request_costs(records: list[dict[str, JsonValue]]) -> list[str]:
    """Describe observed model versions, request costs and elapsed times.

    Args:
        records (list[dict[str, JsonValue]]): Persisted responses, scores and request timings.

    Returns:
        list[str]: Observed cost and timing Markdown lines.
    """
    lines = []
    tokens = sum(record["response"]["usage"].get("input_tokens", 0) for record in records)
    cost = sum(record["response"]["usage"].get("cost", 0) for record in records)
    resolved_models = sorted({record["response"]["model"] for record in records})
    if resolved_models:
        lines.extend(["", "Resolved model: " + ", ".join(f"`{m}`" for m in resolved_models)])
        lines.append(f"OpenRouter reported cost: ${cost:.9f}.")
    elapsed = [record["elapsed_seconds"] for record in records]
    if elapsed:
        lines.extend(
            [
                "",
                f"Input tokens: {tokens:,}. Estimated input cost at $0.042/M: "
                f"${tokens * 0.042 / 1_000_000:.6f}.",
                f"Median request elapsed time: {statistics.median(elapsed):.3f}s; "
                "includes network and retries.",
            ]
        )
    return lines


def _decision_details(rows: list[dict[str, JsonValue]]) -> list[str]:
    """Report the exploratory confidence slice and individual mismatches.

    Args:
        rows (list[dict[str, JsonValue]]): Decisions with reference labels and probabilities.

    Returns:
        list[str]: Confidence slice and individual mismatch Markdown lines.
    """
    lines = []
    strong = [row for row in rows if row["selected_probability"] >= 0.9]
    if strong:
        lines.extend(
            [
                "",
                "Exploratory selected-probability ≥0.9 filter: "
                f"{sum(row['correct'] for row in strong)}/{len(strong)} correct; "
                f"{len(strong)}/{len(rows)} decisions retained.",
                "This is a descriptive slice, not a tuned deployment threshold. "
                "Choice confidence is reported separately.",
            ]
        )
    errors = [row for row in rows if not row["correct"]]
    lines.extend(["", "## Errors", ""])
    lines.extend(
        f"- `{row['case_id']}` / `{row['question_id']}`: expected `{row['expected']}`, "
        f"got `{row['predicted']}` (selected probability {row['selected_probability']:.3f})."
        for row in errors
    )
    if not errors:
        lines.append(
            "No reference-label mismatches on these selected cases. "
            "This does not establish general reliability or validate the labels."
        )
    return lines
