"""Optional source failures remain visible without blocking other sync steps."""

from unittest.mock import Mock

from fitness_tracker.apis.concept2 import Concept2APIError, ResultDocument
from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync._service import SyncService
from fitness_tracker.sync_review.true_coach_to_hevy import RoutineReplacementBatchResult


def service_with_client(store, client):
    deps = SyncDeps(
        store=store,
        hevy=Mock(),
        true_coach=Mock(),
        llm=Mock(),
        dbx=Mock(),
        checkpoints=Mock(),
        concept2=client,
    )
    service = SyncService(deps)
    service._execute_full_sync = Mock(
        return_value=(
            [],
            RoutineReplacementBatchResult(
                status="no_due_workouts", review_bundles=[], apply_results=[]
            ),
            [],
        )
    )
    return service


def test_unconfigured_source_is_skipped(store):
    service = service_with_client(store, None)
    result = service.run()
    assert result.concept2_status == "skipped"
    assert result.outcome == "success"


def test_configured_failure_does_not_block_other_steps(store):
    client = Mock()
    client.results.side_effect = Concept2APIError("failed", "https://log.concept2.com", 401)
    service = service_with_client(store, client)
    result = service.run()
    service._execute_full_sync.assert_called_once()
    assert result.concept2_status == "failed"
    assert result.outcome == "failed"
    assert "Concept2APIError" in result.concept2_error


def test_success_reports_counts(store, payload):
    client = Mock()
    client.results.return_value = [ResultDocument.parse(payload)]
    result = service_with_client(store, client).run()
    assert result.concept2_status == "success"
    assert result.concept2_imported == 1
