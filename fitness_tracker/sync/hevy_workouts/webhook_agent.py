"""Run one targeted Hevy sync through headless Claude Code."""

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


CLAUDE_MODEL = "claude-opus-5-5"
# Claude Code runs without a sandbox, so dontAsk mode denies every tool call outside
# this allowlist. The sync skill needs the fitness-tracker CLI (directly or through
# Varlock), read-only schema checks, and decision edits under reports/ (added per
# run as an absolute path, see run_agent).
ALLOWED_TOOLS = (
    "Read",
    "Glob",
    "Grep",
    "Bash(uv run fitness-tracker:*)",
    "Bash(npm run cli:*)",
    "Bash(varlock run -- uv run alembic current)",
    "Bash(varlock run -- uv run alembic heads)",
    "Bash(varlock run -- uv run alembic check)",
)


@dataclass(frozen=True)
class AgentRunResult:
    """Exit status and private artifacts from one agent run."""

    exit_code: int
    summary_path: Path
    log_path: Path


def run_agent(  # noqa: PLR0913, PLR0915 -- fixed public API and one process lifecycle.
    repo: Path,
    workout_id: str,
    run_dir: Path,
    *,
    claude_bin: str = "claude",
    timeout_seconds: int = 1800,
) -> AgentRunResult:
    """Sync one Hevy API UUID, retaining the agent's summary and process log.

    The log holds Claude Code's stream-json transcript; the summary is its final
    response. User and project Claude settings are skipped because their hooks are
    for interactive coding sessions and could block an unattended run.

    Args:
        repo (Path): FitnessTracker checkout.
        workout_id (str): Hevy API Workout UUID.
        run_dir (Path): Private artifact directory.
        claude_bin (str): Claude Code executable.
        timeout_seconds (int): Maximum agent runtime.

    Returns:
        AgentRunResult: Process outcome and artifact paths.

    Raises:
        ValueError: If the ID or timeout is invalid.
    """
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", workout_id):
        message = "workout_id must be a canonical UUID"
        raise ValueError(message)
    if timeout_seconds <= 0:
        message = "timeout_seconds must be positive"
        raise ValueError(message)

    run_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    run_dir.chmod(0o700)
    summary_path = run_dir / "summary.md"
    log_path = run_dir / "run.log"
    summary_path.write_text("", encoding="utf-8")
    summary_path.chmod(0o600)
    skill_path = repo / ".agents/skills/sync-hevy-workouts/SKILL.md"
    if not skill_path.is_file():
        summary_path.write_text(
            "Claude Code did not start: the sync-hevy-workouts skill is missing.\n",
            encoding="utf-8",
        )
        log_path.write_text("", encoding="utf-8")
        log_path.chmod(0o600)
        return AgentRunResult(2, summary_path, log_path)

    prompt = (
        "Follow the sync-hevy-workouts skill at .agents/skills/sync-hevy-workouts/SKILL.md "
        f"to sync only Hevy API workout UUID {workout_id}. "
        "Read its workflow reference. This unattended request authorizes the targeted "
        "database, Hevy, and True Coach updates described there. Run the targeted "
        "sync-hevy command through `npm run cli -- sync-hevy "
        f"--workout-id {workout_id} --json` and run other fitness-tracker commands through "
        "`npm run cli --` so Varlock supplies credentials. Review evidence, apply clear "
        "decisions, and verify read-back "
        "as the skill requires. Record decisions in sync-decisions.json yourself. "
        "A True Coach item is a clear target when it is the only plausible fit by name "
        "variant (plural, equipment suffix, synonym), position, or prescribed sets, reps or "
        "holds; map a substitution done in a prescription's place with performed_as. "
        "A Concept2 recording is a clear match when it is the only candidate on that "
        "machine, or execution order pairs candidates with Sets, even if Hevy's completion "
        "time or measurements differ. Stop and report the blocker only when two or more "
        "targets or recordings stay plausible, credentials are unavailable, or another "
        "decision needs Cameron; never ask an interactive question. "
        "Do not run main.py, migrate a database, "
        "change code, change Git state, or sync any other workout. "
        "Summarize actual status, imported counts, Concept2 matches or fallback, Hevy "
        "corrections, True Coach results and completion, omissions, graphs, pending retries, "
        "blockers, and the verified True Coach review link when available. "
        "Never call a failed or review-required workout synchronized."
    )
    command = [
        claude_bin,
        "-p",
        prompt,
        "--model",
        CLAUDE_MODEL,
        "--setting-sources",
        "",
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        # A relative Edit rule follows the agent's `cd`, so anchor it to the checkout.
        ",".join((*ALLOWED_TOOLS, f"Edit(/{repo.resolve() / 'reports'}/**)")),
        "--no-session-persistence",
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    with log_path.open("w", encoding="utf-8") as log:
        log_path.chmod(0o600)
        try:
            completed = subprocess.run(  # noqa: S603 -- fixed argv; validated UUID; no shell.
                command,
                cwd=repo,
                env={
                    key: value
                    for key, value in os.environ.items()
                    if key != "HEVY_WEBHOOK_AUTH_TOKEN"
                },
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=timeout_seconds,
                check=False,
            )
            exit_code = completed.returncode
        except subprocess.TimeoutExpired:
            exit_code = 124
        except OSError:
            exit_code = 127

    final_response = _final_response(log_path)
    if final_response:
        summary_path.write_text(final_response, encoding="utf-8")
    else:
        status = (
            "timed out"
            if exit_code == 124
            else "could not start"
            if exit_code == 127
            else "ended without a summary"
        )
        summary_path.write_text(
            f"Claude Code {status} (exit {exit_code}). See private run.log.\n", encoding="utf-8"
        )
    summary_path.chmod(0o600)
    return AgentRunResult(exit_code, summary_path, log_path)


def _final_response(log_path: Path) -> str:
    """Return the final response from a stream-json log, or "" if there is none.

    Args:
        log_path (Path): Process log with one JSON event per line, mixed with stderr.

    Returns:
        str: The last result event's text.
    """
    final = ""
    for line in log_path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            result = event.get("result")
            final = result if isinstance(result, str) else ""
    return final
