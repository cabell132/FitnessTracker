"""Checks for the unattended targeted sync process boundary."""

import json
import subprocess
from pathlib import Path

import pytest

from fitness_tracker.sync.hevy_workouts.webhook_agent import run_agent


WORKOUT_ID = "529077ee-4d03-4f34-84b7-c3e380129527"


def _repo_with_skill(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    skill = repo / ".agents/skills/sync-hevy-workouts/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("# Sync Hevy Workouts\n", encoding="utf-8")
    return repo


def test_runs_targeted_headless_claude_with_private_artifacts(  # noqa: PLR0915
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo_with_skill(tmp_path)
    monkeypatch.setenv("HEVY_WEBHOOK_AUTH_TOKEN", "receiver-only-secret")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        kwargs["stdout"].write(
            "stderr noise\n"
            + json.dumps({"type": "assistant"})
            + "\n"
            + json.dumps({"type": "result", "result": "Verified workout.\n"})
            + "\n"
        )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = run_agent(repo, WORKOUT_ID, tmp_path / "runs" / "one", claude_bin="/fake/claude")

    command, options = calls[0]
    assert command[:2] == ["/fake/claude", "-p"]
    prompt = command[2]
    assert command[command.index("--model") + 1] == "claude-opus-5-5"
    assert command[command.index("--setting-sources") + 1] == ""
    assert command[command.index("--permission-mode") + 1] == "dontAsk"
    allowed = command[command.index("--allowedTools") + 1].split(",")
    assert "Bash(npm run cli:*)" in allowed
    # Absolute, so a `cd` by the agent cannot move the editable directory.
    assert f"Edit(/{repo.resolve()}/reports/**)" in allowed
    assert not any("upgrade" in tool for tool in allowed)
    assert prompt.count(WORKOUT_ID) == 2
    assert ".agents/skills/sync-hevy-workouts/SKILL.md" in prompt
    assert "npm run cli -- sync-hevy" in prompt
    assert "Do not run main.py, migrate a database, change code, change Git state" in prompt
    assert options["cwd"] == repo
    assert "HEVY_WEBHOOK_AUTH_TOKEN" not in options["env"]
    assert options["stderr"] is subprocess.STDOUT
    assert options["timeout"] == 1800
    assert result.exit_code == 0
    assert result.summary_path.read_text(encoding="utf-8") == "Verified workout.\n"
    assert result.log_path.read_text(encoding="utf-8").startswith("stderr noise\n")
    assert result.summary_path.parent.stat().st_mode & 0o777 == 0o700
    assert result.summary_path.stat().st_mode & 0o777 == 0o600
    assert result.log_path.stat().st_mode & 0o777 == 0o600


def test_rejects_invalid_workout_id_before_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_run(*args, **kwargs):
        pytest.fail("Claude Code must not start for invalid input")

    monkeypatch.setattr(subprocess, "run", unexpected_run)
    with pytest.raises(ValueError, match="canonical UUID"):
        run_agent(tmp_path, "../../bad", tmp_path / "run")


def test_missing_skill_returns_clear_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_run(*args, **kwargs):
        pytest.fail("Claude Code must not start without its skill")

    monkeypatch.setattr(subprocess, "run", unexpected_run)
    result = run_agent(tmp_path, WORKOUT_ID, tmp_path / "run")
    assert result.exit_code == 2
    assert "skill is missing" in result.summary_path.read_text(encoding="utf-8")
    assert result.log_path.exists()


def test_timeout_returns_failure_without_agent_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo_with_skill(tmp_path)

    def timed_out(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timed_out)
    result = run_agent(repo, WORKOUT_ID, tmp_path / "run", timeout_seconds=3)
    assert result.exit_code == 124
    assert "timed out" in result.summary_path.read_text(encoding="utf-8")
