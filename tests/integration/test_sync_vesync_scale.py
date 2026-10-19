"""Standalone scale import and True Coach weight posting."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine

from scripts import sync_vesync_scale


def test_post_truecoach_runs_after_scale_import(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMAIL", "example@example.invalid")
    monkeypatch.setenv("TRUECOACH_PASSWORD", "unused")
    monkeypatch.setenv("VESYNC_EMAIL", "scale@example.invalid")
    monkeypatch.setenv("VESYNC_PASSWORD", "unused")
    monkeypatch.setenv("VESYNC_ATHLETE_MODE", "true")
    monkeypatch.setattr(
        sync_vesync_scale, "create_database_engine", lambda: create_engine("sqlite://")
    )
    scale = MagicMock()
    true_coach = MagicMock()
    monkeypatch.setattr(sync_vesync_scale.VeSyncClient, "from_env", lambda: scale)
    monkeypatch.setattr(sync_vesync_scale, "TrueCoachClient", lambda **_: true_coach)
    steps: list[str] = []

    def import_scale(store, client, *, athlete_mode):
        assert client is scale
        assert athlete_mode is True
        steps.append("import")
        return SimpleNamespace(scanned=1, inserted=1, updated=0, excluded=0, invalid=0)

    class WeightSync:
        def __init__(self, store, target):
            assert target is true_coach

        def sync_vesync_weights(self):
            steps.append("post")
            return 1

    monkeypatch.setattr(sync_vesync_scale, "sync_vesync_weigh_ins", import_scale)
    monkeypatch.setattr(sync_vesync_scale, "TrackerToTrueCoachSyncronizer", WeightSync)

    sync_vesync_scale.main(["--post-truecoach"])

    assert steps == ["import", "post"]


def test_missing_scale_credentials_stop_before_database_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("VESYNC_EMAIL", raising=False)
    monkeypatch.delenv("VESYNC_PASSWORD", raising=False)
    engine = MagicMock()
    monkeypatch.setattr(sync_vesync_scale, "create_database_engine", engine)

    with pytest.raises(SystemExit) as error:
        sync_vesync_scale.main(["--post-truecoach"])

    assert error.value.code == 2
    engine.assert_not_called()
