"""Completion selection at the reconciliation boundary, including missing timing."""

from datetime import UTC, datetime

import pytest

from fitness_tracker.apis.hevy_app.types import Workout
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.database.models.hevy_app import HevyAppExercise
from fitness_tracker.database.models.tracker import Sets
from fitness_tracker.sync.concept2_tracker import Concept2SyncService
from fitness_tracker.sync.concept2_tracker.matching import match_recordings
from fitness_tracker.sync.hevy_workouts.importing import persist_workout
from fitness_tracker.sync.hevy_workouts.reconciliation import reconcile
from tests.integration.sync.hevy_workouts.test_workflow import (
    _performed_evidence,
    _recording_with_strokes,
)


@pytest.fixture
def evidence(store):
    public, raw = _performed_evidence(cardio=True)
    rich = WebWorkout.model_validate(raw)
    with store.unit_of_work() as tx:
        tx.orm.add(
            HevyAppExercise(
                id="template", name="Rowing Machine", type="distance_duration", equipment="machine"
            )
        )
        persist_workout(tx, Workout.model_validate(public), rich)
    document = _recording_with_strokes()
    Concept2SyncService(store).import_documents([document])
    return rich, document


@pytest.mark.parametrize(
    "timing",
    [
        (None, "2026-01-01T00:30:00Z", "concept2"),
        ("2026-01-01T00:30:00Z", "2026-01-01T00:30:00Z", "concept2"),
        ("2026-01-01T01:29:45.117+01:00", "2026-01-01T00:29:45.117Z", "hevy"),
    ],
)
def test_completion_uses_available_earlier_instant(store, evidence, timing):
    finish, expected, provider = timing
    rich, document = evidence
    rich.exercises[0].sets[0].completed_at = datetime.fromisoformat(finish) if finish else None
    corrections = reconcile(store, rich, (match_recordings(rich, [document]), {"0:0": "1:0"}))
    assert corrections[0].completed_at == datetime.fromisoformat(expected)
    assert store.query_one(Sets, index=0).completion_source == provider


def test_earlier_hevy_finish_cannot_place_effort_before_workout_start(store, evidence):
    rich, document = evidence
    rich.exercises[0].sets[0].completed_at = datetime(2026, 1, 1, 0, 2, tzinfo=UTC)
    with pytest.raises(ValueError, match="outside the Hevy Workout"):
        reconcile(store, rich, (match_recordings(rich, [document]), {"0:0": "1:0"}))
    assert store.query_one(Sets, index=0).duration_seconds == 240
