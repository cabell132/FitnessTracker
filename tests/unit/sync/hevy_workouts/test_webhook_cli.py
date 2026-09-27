"""Webhook operator commands and startup guards."""

import json

import pytest

from fitness_tracker.cli import main
from fitness_tracker.sync.hevy_workouts import webhook_cli


def test_status_dispatches_without_platform_credentials(monkeypatch, capsys) -> None:
    class Inbox:
        def status(self):
            return [{"workout_id": "one", "status": "pending"}]

    monkeypatch.setattr(webhook_cli, "_inbox", Inbox)
    assert main(["hevy-webhook", "status"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "jobs": [{"workout_id": "one", "status": "pending"}]
    }


def test_receiver_requires_a_long_token_before_listening(monkeypatch, capsys) -> None:
    monkeypatch.setattr(webhook_cli, "_inbox", object)
    monkeypatch.delenv("HEVY_WEBHOOK_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(
        webhook_cli.uvicorn,
        "run",
        lambda *args, **kwargs: pytest.fail("receiver must not start"),
    )
    assert main(["hevy-webhook", "serve"]) == 2
    assert "HEVY_WEBHOOK_AUTH_TOKEN" in capsys.readouterr().out


def test_receiver_requires_migrated_inbox(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/empty.db")
    with pytest.raises(RuntimeError, match="schema is missing"):
        webhook_cli._inbox()
