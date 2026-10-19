"""Evaluate frozen Routine judgments without changing application or training data.

Prepare: uv run python -m scripts.evaluate_jev
Call Jev: varlock run --path SHARED_CREDENTIALS --filter OPENROUTER_API_KEY --
          uv run python -m scripts.evaluate_jev --run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import JsonValue

from scripts.jev_evaluation import (
    MODEL,
    Answer,
    Case,
    Question,
    Response,
    report,
    score,
)

__all__ = ["MODEL", "Answer", "Case", "Question", "Response", "report", "score"]

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIRECTORY = ROOT / "reports/jev-evaluation/2026-09-30"
ENDPOINT = "https://openrouter.ai/api/alpha/decisions"


def write_json(path: Path, value: JsonValue) -> None:
    """Write reviewable artifacts with stable formatting.

    Args:
        path (Path): Destination for the formatted JSON artifact.
        value (JsonValue): JSON-compatible artifact contents.
    """
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def payload(case: Case) -> dict[str, JsonValue]:
    """Keep labels, rationales and source paths out of model inputs.

    Args:
        case (Case): Frozen case with independent reference labels.

    Returns:
        dict[str, JsonValue]: Label-free model request.
    """
    return {
        "model": MODEL,
        "state": case.state,
        "questions": {
            key: question.model_dump(exclude_none=True) for key, question in case.questions.items()
        },
    }


def digest(value: JsonValue) -> str:
    """Hash a request consistently for reproducibility.

    Args:
        value (JsonValue): JSON-compatible artifact contents.

    Returns:
        str: Stable SHA-256 of the canonical JSON representation.
    """
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def load_cases(directory: Path) -> list[Case]:
    """Load frozen reference cases and verify their local evidence paths.

    Args:
        directory (Path): Local evaluation artifact directory.

    Returns:
        list[Case]: Validated cases with available local evidence.

    Raises:
        ValueError: Source evidence, labels or answer values fail validation.
    """
    cases: list[Case] = []
    for filename in ("mode-cases.json", "timer-cases.json"):
        data = json.loads((directory / filename).read_text())
        if not isinstance(data, list):
            message = "Case files must contain arrays"
            raise ValueError(message)  # noqa: TRY004 - malformed files retain ValueError.
        cases.extend(Case.model_validate(item) for item in data)
    if len({case.id for case in cases}) != len(cases):
        message = "Case IDs must be unique"
        raise ValueError(message)
    for case in cases:
        if case.cohort == "real" and not case.source_paths:
            message = "Real cases require evidence references"
            raise ValueError(message)
        for source in case.source_paths:
            if not (ROOT / source).is_file():
                message = f"Missing source artifact: {source}"
                raise ValueError(message)
    return cases


def evaluate(case: Case, api_key: str) -> tuple[Response, float]:
    """Send one focused item with its independent questions in a single call.

    Args:
        case (Case): Frozen case with independent reference labels.
        api_key (str): Provider credential used only in the Authorization header.

    Returns:
        tuple[Response, float]: Provider response and elapsed seconds including retries.

    Raises:
        SystemExit: The request failed or the required credential is unavailable.
        ValueError: Source evidence, labels or answer values fail validation.
    """
    request = Request(  # noqa: S310 - endpoint is the fixed HTTPS OpenRouter URL.
        ENDPOINT,
        data=json.dumps(payload(case)).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as result:  # noqa: S310
                response = Response.model_validate_json(result.read())
            break
        except HTTPError as error:
            if error.code in (429, 529) and attempt < 2:
                time.sleep(2 ** (attempt + 1))
                continue
            message = f"Jev request failed with HTTP {error.code}; no error body logged"
            raise SystemExit(message) from None
        except (URLError, TimeoutError):
            message = "Jev connection failed; request details were not logged"
            raise SystemExit(message) from None
    if (
        not (response.model == MODEL or response.model.startswith(f"{MODEL}-"))
        or response.answers.keys() != case.questions.keys()
    ):
        message = "API returned a different model or a different question set"
        raise ValueError(message)
    return response, time.perf_counter() - started


def main() -> None:
    """Prepare a frozen experiment and run inference only when requested.

    Raises:
        SystemExit: The request failed or the required credential is unavailable.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIRECTORY)
    parser.add_argument(
        "--run", action="store_true", help="Send cases to Jev using OPENROUTER_API_KEY"
    )
    args = parser.parse_args()
    cases = load_cases(args.directory)
    destination = args.directory / "results.json"
    if destination.exists():
        message = "Results already exist; use a new directory to preserve the original run"
        raise SystemExit(message)
    _prepare_cases(args.directory, cases)
    if not args.run:
        return
    _run_cases(args.directory, cases)


def _prepare_cases(directory: Path, cases: list[Case]) -> None:
    """Write frozen requests and provenance before optional inference.

    Args:
        directory (Path): Local evaluation artifact directory.
        cases (list[Case]): Selected frozen reference cases.
    """
    requests = [
        {"case_id": case.id, "request_sha256": digest(payload(case)), "request": payload(case)}
        for case in cases
    ]
    write_json(directory / "requests.json", requests)
    write_json(
        directory / "benchmark.json",
        {
            "prepared_at": datetime.now(UTC).isoformat(),
            "model": MODEL,
            "cases": [case.model_dump(exclude_none=True) for case in cases],
            "source_sha256": {
                source: hashlib.sha256((ROOT / source).read_bytes()).hexdigest()
                for source in sorted({source for case in cases for source in case.source_paths})
            },
        },
    )
    print(  # noqa: T201 - command-line preparation status.
        json.dumps(
            {
                "cases": len(cases),
                "decisions": sum(len(case.questions) for case in cases),
                "cohorts": dict(Counter(case.cohort for case in cases)),
                "status": "prepared",
            }
        )
    )


def _run_cases(directory: Path, cases: list[Case]) -> None:
    """Persist each response before continuing the paid inference run.

    Args:
        directory (Path): Local evaluation artifact directory.
        cases (list[Case]): Selected frozen reference cases.

    Raises:
        SystemExit: The request failed or the required credential is unavailable.
        ValueError: Source evidence, labels or answer values fail validation.
    """
    destination = directory / "results.json"
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        message = "OPENROUTER_API_KEY is missing; cases are prepared, Jev has not been called"
        raise SystemExit(message)
    records = []
    for case in cases:
        response, elapsed = evaluate(case, key)
        if records and response.model != records[0]["response"]["model"]:
            message = "Resolved model version changed during the run"
            raise ValueError(message)
        records.append(
            {
                "case_id": case.id,
                "request_sha256": digest(payload(case)),
                "evaluated_at": datetime.now(UTC).isoformat(),
                "elapsed_seconds": elapsed,
                "response": response.model_dump(exclude_none=True),
                "scores": score(case, response),
            }
        )
        write_json(destination, records)
        report(directory, records, cases)
        print(  # noqa: T201 - command-line progress status.
            f"Evaluated {len(records)}/{len(cases)} cases", flush=True
        )


if __name__ == "__main__":
    main()
