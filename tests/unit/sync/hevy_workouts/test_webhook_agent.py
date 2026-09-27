"""Checks for the unattended targeted sync process boundary."""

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


def test_runs_targeted_noninteractive_codex_with_private_artifacts(  # noqa: PLR0915
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo_with_skill(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HEVY_WEBHOOK_AUTH_TOKEN", "receiver-only-secret")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        Path(command[command.index("--output-last-message") + 1]).write_text(
            "Verified workout.\n", encoding="utf-8"
        )
        kwargs["stdout"].write("private process output\n")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = run_agent(repo, WORKOUT_ID, tmp_path / "runs" / "one", codex_bin="/fake/codex")

    command, options = calls[0]
    assert command[:4] == ["/fake/codex", "exec", "--cd", str(repo)]
    assert command[4:10] == [
        "--sandbox",
        "workspace-write",
        "-c",
        'approval_policy="never"',
        "-c",
        "sandbox_workspace_write.network_access=true",
    ]
    assert command[command.index("--add-dir") + 1] == str(tmp_path / ".cache/uv")
    assert command[-1].count(WORKOUT_ID) == 2
    assert "$sync-hevy-workouts" in command[-1]
    assert "npm run cli -- sync-hevy" in command[-1]
    assert "Do not run main.py, migrate a database, change code, change Git state" in command[-1]
    assert options["cwd"] == repo
    assert "HEVY_WEBHOOK_AUTH_TOKEN" not in options["env"]
    assert options["stderr"] is subprocess.STDOUT
    assert options["timeout"] == 1800
    assert result.exit_code == 0
    assert result.summary_path.read_text(encoding="utf-8") == "Verified workout.\n"
    assert result.log_path.read_text(encoding="utf-8") == "private process output\n"
    assert result.summary_path.parent.stat().st_mode & 0o777 == 0o700
    assert result.summary_path.stat().st_mode & 0o777 == 0o600
    assert result.log_path.stat().st_mode & 0o777 == 0o600


def test_rejects_invalid_workout_id_before_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_run(*args, **kwargs):
        pytest.fail("Codex must not start for invalid input")

    monkeypatch.setattr(subprocess, "run", unexpected_run)
    with pytest.raises(ValueError, match="canonical UUID"):
        run_agent(tmp_path, "../../bad", tmp_path / "run")


def test_missing_skill_returns_clear_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_run(*args, **kwargs):
        pytest.fail("Codex must not start without its skill")

    monkeypatch.setattr(subprocess, "run", unexpected_run)
    result = run_agent(tmp_path, WORKOUT_ID, tmp_path / "run")
    assert result.exit_code == 2
    assert "skill is missing" in result.summary_path.read_text(encoding="utf-8")
    assert result.log_path.exists()


def test_timeout_returns_failure_without_agent_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo_with_skill(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))

    def timed_out(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timed_out)
    result = run_agent(repo, WORKOUT_ID, tmp_path / "run", timeout_seconds=3)
    assert result.exit_code == 124
    assert "timed out" in result.summary_path.read_text(encoding="utf-8")
