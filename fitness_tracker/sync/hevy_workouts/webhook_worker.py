"""Run queued Hevy Workouts through Claude Code and verify the targeted sync result."""

import fcntl
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from fitness_tracker.sync.hevy_workouts.webhook_agent import AgentRunResult, run_agent
from fitness_tracker.sync.hevy_workouts.webhook_inbox import JobOutcome, WebhookInbox

Agent = Callable[[Path, str, Path], AgentRunResult]
Verifier = Callable[[Path, str], tuple[JobOutcome, str | None]]


def verify_sync(repo: Path, workout_id: str) -> tuple[JobOutcome, str | None]:
    """Rerun the idempotent targeted command and trust its verified JSON result.

    Args:
        repo (Path): FitnessTracker checkout.
        workout_id (str): Hevy API Workout UUID.

    Returns:
        tuple[JobOutcome, str | None]: Verified outcome and a safe operator-facing error.
    """
    try:
        result = subprocess.run(  # noqa: S603 -- fixed Python module and validated inbox ID.
            [
                sys.executable,
                "-m",
                "fitness_tracker.cli",
                "sync-hevy",
                "--workout-id",
                workout_id,
                "--json",
            ],
            cwd=repo,
            env={
                key: value for key, value in os.environ.items() if key != "HEVY_WEBHOOK_AUTH_TOKEN"
            },
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        payload = json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return "failed", "Targeted verification did not return valid JSON"
    outcomes = payload.get("workouts", [])
    matching = [item for item in outcomes if item.get("workout_id") == workout_id]
    if len(matching) != 1:
        return "failed", "Targeted verification did not report this Workout"
    status = matching[0].get("status")
    if result.returncode == 0 and payload.get("ok") is True and status == "complete":
        return "complete", None
    if status == "review_required":
        return "review_required", "Review is required; inspect sync artifacts"
    return "failed", "Targeted verification was incomplete; inspect sync artifacts"


class WebhookWorker:
    """Consume one durable job at a time and preserve all unfinished work."""

    def __init__(  # noqa: PLR0913 - Inject the two external process boundaries.
        self,
        inbox: WebhookInbox,
        repo: Path,
        *,
        agent: Agent = run_agent,
        verifier: Verifier = verify_sync,
    ) -> None:
        """Bind the durable inbox, checkout, agent launcher and verifier.

        Args:
            inbox (WebhookInbox): Durable job store.
            repo (Path): FitnessTracker checkout.
            agent (Agent): Claude Code process launcher.
            verifier (Verifier): Targeted sync result checker.
        """
        self.inbox = inbox
        self.repo = repo
        self.agent = agent
        self.verifier = verifier

    def run_once(self) -> dict[str, str | int] | None:
        """Process one due job, or return None when the queue is idle.

        Returns:
            dict[str, str | int] | None: Processed job event, or None if none is due.
        """
        job = self.inbox.next_due()
        if job is None:
            return None
        run_dir = (
            self.repo
            / "reports/hevy-webhook"
            / job.workout_id
            / f"generation-{job.generation}-attempt-{job.attempts}"
        )
        try:
            lock_path = self.repo / "reports/hevy-webhook/sync.lock"
            lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with lock_path.open("a+", encoding="utf-8") as lock:
                lock_path.chmod(0o600)
                fcntl.flock(lock, fcntl.LOCK_EX)
                agent_result = self.agent(self.repo, job.workout_id, run_dir)
                if agent_result.exit_code == 0:
                    outcome, error = self.verifier(self.repo, job.workout_id)
                else:
                    outcome = "failed"
                    error = (
                        f"Claude Code exited {agent_result.exit_code}; see {agent_result.log_path}"
                    )
        except Exception as exc:  # noqa: BLE001 - A job must remain retryable after runner failure.
            outcome = "failed"
            error = f"Worker raised {type(exc).__name__}"
        self.inbox.finish(job, outcome, error=error)
        return {"workout_id": job.workout_id, "generation": job.generation, "status": outcome}

    def run_forever(self) -> None:
        """Hold one host-level worker lock, recovering an interrupted claim."""
        root = self.repo / "reports/hevy-webhook"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        root.chmod(0o700)
        lock_path = root / "worker.lock"
        with lock_path.open("a+", encoding="utf-8") as lock:
            lock_path.chmod(0o600)
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.inbox.recover_running()
            while True:
                event = self.run_once()
                if event is None:
                    time.sleep(5)
                else:
                    sys.stdout.write(json.dumps(event) + "\n")
                    sys.stdout.flush()
