"""Worker classification from agent runs and verified sync outcomes."""

import json
import fcntl
import subprocess
from pathlib import Path
from types import SimpleNamespace

from fitness_tracker.sync.hevy_workouts.webhook_agent import AgentRunResult
from fitness_tracker.sync.hevy_workouts.webhook_inbox import DueJob
from fitness_tracker.sync.hevy_workouts.webhook_worker import WebhookWorker, verify_sync

WORKOUT_ID = "f1085cdb-32b2-4003-967d-53a3af8eaecb"


class FakeInbox:
    def __init__(self) -> None:
        self.job = DueJob(WORKOUT_ID, 3, 1)
        self.finished = None

    def next_due(self):
        job, self.job = self.job, None
        return job

    def finish(self, job, outcome, *, error=None):
        self.finished = (job, outcome, error)


def test_worker_requires_targeted_verification_after_agent_success(tmp_path: Path) -> None:
    inbox = FakeInbox()
    calls = []

    def agent(repo, workout_id, run_dir):
        calls.append((repo, workout_id, run_dir))
        return AgentRunResult(0, run_dir / "summary.md", run_dir / "run.log")

    worker = WebhookWorker(
        inbox, tmp_path, agent=agent, verifier=lambda repo, workout_id: ("complete", None)
    )
    assert worker.run_once() == {"workout_id": WORKOUT_ID, "generation": 3, "status": "complete"}
    assert calls[0][1] == WORKOUT_ID
    assert inbox.finished == (DueJob(WORKOUT_ID, 3, 1), "complete", None)


def test_worker_retries_agent_failure_without_claiming_completion(tmp_path: Path) -> None:
    inbox = FakeInbox()

    def agent(repo, workout_id, run_dir):
        return AgentRunResult(124, run_dir / "summary.md", run_dir / "run.log")

    def verifier(repo, workout_id):
        message = "verification should not run after a failed agent"
        raise AssertionError(message)

    worker = WebhookWorker(inbox, tmp_path, agent=agent, verifier=verifier)
    assert worker.run_once()["status"] == "failed"
    assert inbox.finished[1] == "failed"
    assert "Claude Code exited 124" in inbox.finished[2]


def test_worker_holds_the_sweep_lock_through_verification(tmp_path: Path) -> None:
    inbox = FakeInbox()

    def assert_locked():
        with (tmp_path / "reports/hevy-webhook/sync.lock").open("a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
        message = "sweep lock was available during processing"
        raise AssertionError(message)

    def agent(repo, workout_id, run_dir):
        assert_locked()
        return AgentRunResult(0, run_dir / "summary.md", run_dir / "run.log")

    def verifier(repo, workout_id):
        assert_locked()
        return "complete", None

    assert (
        WebhookWorker(inbox, tmp_path, agent=agent, verifier=verifier).run_once()["status"]
        == "complete"
    )


def test_verify_sync_accepts_only_complete_targeted_result(monkeypatch, tmp_path: Path) -> None:
    def result(status, code=0):
        return SimpleNamespace(
            returncode=code,
            stdout=json.dumps(
                {
                    "ok": code == 0,
                    "workouts": [{"workout_id": WORKOUT_ID, "status": status}],
                }
            ),
        )

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: result("complete"))
    assert verify_sync(tmp_path, WORKOUT_ID) == ("complete", None)

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: result("review_required", 2))
    assert verify_sync(tmp_path, WORKOUT_ID) == (
        "review_required",
        "Review is required; inspect sync artifacts",
    )

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: result("review_ready"))
    assert verify_sync(tmp_path, WORKOUT_ID)[0] == "failed"
