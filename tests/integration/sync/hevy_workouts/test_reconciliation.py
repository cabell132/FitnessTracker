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


def test_concept2_effort_before_hevy_start_requires_explicit_approval(store, evidence):
    rich, document = evidence
    rich.start_time = int(datetime(2026, 1, 1, 0, 28, tzinfo=UTC).timestamp())
    rich.exercises[0].sets[0].completed_at = None

    with pytest.raises(ValueError, match="outside the Hevy Workout"):
        reconcile(store, rich, (match_recordings(rich, [document]), {"0:0": "1:0"}))

    assert store.query_one(Sets, index=0).duration_seconds == 240


def test_approved_concept2_early_start_preserves_exact_effort_and_hevy_bounds(store, evidence):
    rich, document = evidence
    rich.start_time = int(datetime(2026, 1, 1, 0, 28, tzinfo=UTC).timestamp())
    rich.exercises[0].sets[0].completed_at = None
    original_bounds = rich.start_time, rich.end_time

    corrections = reconcile(
        store,
        rich,
        (match_recordings(rich, [document]), {"0:0": "1:0"}),
        early_start_approvals={"1:0": "Athlete started Hevy after beginning the Concept2 effort"},
    )

    expected_finish = datetime(2026, 1, 1, 0, 30, tzinfo=UTC)
    assert corrections[0].duration_seconds == 240.5
    assert corrections[0].completed_at == expected_finish
    target = store.query_one(Sets, index=0)
    assert target.duration_seconds == 240.5
    assert target.completed_at.replace(tzinfo=UTC) == expected_finish
    assert target.completion_source == "concept2"
    assert (rich.start_time, rich.end_time) == original_bounds


def test_early_start_approval_cannot_allow_concept2_finish_after_hevy_end(store, evidence):
    rich, document = evidence
    rich.start_time = int(datetime(2026, 1, 1, 0, 28, tzinfo=UTC).timestamp())
    rich.exercises[0].sets[0].completed_at = None
    matches = match_recordings(rich, [document])
    rich.end_time = int(datetime(2026, 1, 1, 0, 29, tzinfo=UTC).timestamp())

    with pytest.raises(ValueError, match="outside the Hevy Workout"):
        reconcile(
            store,
            rich,
            (matches, {"0:0": "1:0"}),
            early_start_approvals={"1:0": "Athlete started Hevy late"},
        )

    assert store.query_one(Sets, index=0).duration_seconds == 240


@pytest.mark.parametrize(
    "approval_case",
    [
        ("1:0", {"1:0": "  "}),
        ("1:0", {"99:0": "Athlete started Hevy late"}),
        ("no_match", {"1:0": "Athlete started Hevy late"}),
    ],
    ids=["blank-reason", "unknown-recording", "unselected-recording"],
)
def test_early_start_approval_requires_selected_source_and_reason(store, evidence, approval_case):
    rich, document = evidence
    selection, approvals = approval_case

    with pytest.raises(ValueError, match="Concept2"):
        reconcile(
            store,
            rich,
            (match_recordings(rich, [document]), {"0:0": selection}),
            early_start_approvals=approvals,
        )

    assert store.query_one(Sets, index=0).duration_seconds == 240
