"""ASGI behavior of the Hevy webhook receiver."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from starlette.testclient import TestClient

from fitness_tracker.database import Store
from fitness_tracker.database.models.sync import HevyWebhookJob
from fitness_tracker.sync.hevy_workouts.webhook_agent import AgentRunResult
from fitness_tracker.sync.hevy_workouts.webhook_http import create_app
from fitness_tracker.sync.hevy_workouts.webhook_inbox import WebhookInbox
from fitness_tracker.sync.hevy_workouts.webhook_worker import WebhookWorker

WORKOUT_ID = "c75c536a-77f6-4810-9443-37b462e760a6"
SECRET = "shared-secret"


def client(enqueue: Callable[[str], None]) -> TestClient:
    return TestClient(create_app(SECRET, enqueue))


def test_valid_notification_enqueues_workout_id() -> None:
    enqueued: list[str] = []

    response = client(enqueued.append).post(
        "/webhooks/hevy",
        headers={"Authorization": SECRET},
        json={"workoutId": WORKOUT_ID, "other": "ignored"},
    )

    assert response.status_code == 200
    assert enqueued == [WORKOUT_ID]


@pytest.mark.parametrize("authorization", [None, "wrong", f"Bearer {SECRET}"])
def test_unauthorized_notification_is_rejected(authorization: str | None) -> None:
    enqueued: list[str] = []
    headers = {"Authorization": authorization} if authorization is not None else {}

    response = client(enqueued.append).post(
        "/webhooks/hevy", headers=headers, json={"workoutId": WORKOUT_ID}
    )

    assert response.status_code == 401
    assert enqueued == []


@pytest.mark.parametrize(
    "body",
    [b"not-json", b"[]", b"{}", b'{"workoutId": 1}', b'{"workoutId": "wrong"}'],
)
def test_malformed_notification_is_rejected(body: bytes) -> None:
    enqueued: list[str] = []

    response = client(enqueued.append).post(
        "/webhooks/hevy", headers={"Authorization": SECRET}, content=body
    )

    assert response.status_code == 400
    assert enqueued == []


def test_oversized_notification_is_rejected() -> None:
    enqueued: list[str] = []

    response = client(enqueued.append).post(
        "/webhooks/hevy", headers={"Authorization": SECRET}, content=b"x" * 4097
    )

    assert response.status_code == 413
    assert enqueued == []


def test_enqueue_failure_is_retryable() -> None:
    def fail(_workout_id: str) -> None:
        raise RuntimeError

    response = client(fail).post(
        "/webhooks/hevy", headers={"Authorization": SECRET}, json={"workoutId": WORKOUT_ID}
    )

    assert response.status_code == 503


def test_healthz() -> None:
    response = client(lambda _workout_id: None).get("/healthz")

    assert response.status_code == 200


def test_receiver_persists_a_job_that_the_worker_completes(tmp_path) -> None:
    store = Store(create_engine(f"sqlite:///{tmp_path}/webhook.db"))
    store.init_db()
    inbox = WebhookInbox(store)
    response = client(inbox.enqueue).post(
        "/webhooks/hevy", headers={"Authorization": SECRET}, json={"workoutId": WORKOUT_ID}
    )
    assert response.status_code == 200
    assert inbox.status()[0]["status"] == "pending"

    def agent(repo, workout_id, run_dir):
        assert workout_id == WORKOUT_ID
        return AgentRunResult(0, run_dir / "summary.md", run_dir / "run.log")

    worker = WebhookWorker(
        inbox,
        tmp_path,
        agent=agent,
        verifier=lambda repo, workout_id: ("complete", None),
    )
    # Make the persisted job due without waiting for the real debounce clock.
    with store.unit_of_work() as tx:
        row = tx.orm.get(HevyWebhookJob, WORKOUT_ID)
        row.available_at = datetime.now(UTC) - timedelta(seconds=1)
    assert worker.run_once()["status"] == "complete"
    assert inbox.status()[0]["status"] == "complete"
