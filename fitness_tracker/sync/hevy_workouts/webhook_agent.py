"""Run one targeted Hevy sync through noninteractive Codex."""

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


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
    codex_bin: str = "/usr/bin/codex",
    timeout_seconds: int = 1800,
) -> AgentRunResult:
    """Sync one Hevy API UUID, retaining the agent's summary and process log.

    Args:
        repo (Path): FitnessTracker checkout.
        workout_id (str): Hevy API Workout UUID.
        run_dir (Path): Private artifact directory.
        codex_bin (str): Codex executable.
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
            "Codex did not start: the sync-hevy-workouts skill is missing.\n",
            encoding="utf-8",
        )
        log_path.write_text("", encoding="utf-8")
        log_path.chmod(0o600)
        return AgentRunResult(2, summary_path, log_path)
    uv_cache = Path.home() / ".cache" / "uv"
    uv_cache.mkdir(parents=True, exist_ok=True)

    prompt = (
        "Use $sync-hevy-workouts at .agents/skills/sync-hevy-workouts/SKILL.md "
        f"to sync only Hevy API workout UUID {workout_id}. "
        "Read its workflow reference. This unattended request authorizes the targeted "
        "database, Hevy, and True Coach updates described there. Run the targeted "
        "sync-hevy command through `npm run cli -- sync-hevy "
        f"--workout-id {workout_id} --json` and use Varlock for any credential-dependent "
        "follow-up commands. Review evidence, apply clear decisions, and verify read-back "
        "as the skill requires. If correspondence is ambiguous, credentials are unavailable, "
        "or another decision needs Cameron, stop this workout and report the blocker; "
        "never guess or ask an interactive question. Do not run main.py, migrate a database, "
        "change code, change Git state, or sync any other workout. "
        "Summarize actual status, imported counts, Concept2 matches or fallback, Hevy "
        "corrections, True Coach results and completion, omissions, graphs, pending retries, "
        "blockers, and the verified True Coach review link when available. "
        "Never call a failed or review-required workout synchronized."
    )
    command = [
        codex_bin,
        "exec",
        "--cd",
        str(repo),
        "--sandbox",
        "workspace-write",
        "-c",
        'approval_policy="never"',
        "-c",
        "sandbox_workspace_write.network_access=true",
        "--add-dir",
        str(uv_cache),
        "--color",
        "never",
        "--output-last-message",
        str(summary_path),
        prompt,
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

    if not summary_path.stat().st_size:
        status = (
            "timed out"
            if exit_code == 124
            else "could not start"
            if exit_code == 127
            else "ended without a summary"
        )
        summary_path.write_text(
            f"Codex {status} (exit {exit_code}). See private run.log.\n", encoding="utf-8"
        )
    summary_path.chmod(0o600)
    return AgentRunResult(exit_code, summary_path, log_path)
